"""Learns the camera -> screen homography while the game runs (no calibration screen).

The game knows where it draws every target; the camera sees where the objects are. Each time
the camera sees exactly as many objects as there are targets, (camera centre, screen centre)
pairs are stored. With enough well spread pairs, cv2.findHomography (RANSAC) gives the mapping.

The projector and camera show a target a little later than the game drew it, so the target
position is taken from LATENCY_S before the camera frame (tahmin: ~80 ms; RANSAC absorbs the rest).
"""
import math
from collections import deque
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

Point = Tuple[float, float]
LATENCY_S = 0.08


class HomographyLearner:
    def __init__(self, screen_size, min_pairs: int = 30, refit_every: int = 20, max_pairs: int = 400):
        self.screen_w, self.screen_h = screen_size
        self.min_pairs = min_pairs
        self.refit_every = refit_every
        self.pairs = deque(maxlen=max_pairs)
        self.history = deque(maxlen=240)          # (time, [target screen positions])
        self.H: Optional[np.ndarray] = None
        self.error: Optional[float] = None
        self._new = 0
        self._wide = False
        self._check = deque(maxlen=40)

    def record_targets(self, t: float, positions: Sequence[Point]) -> None:
        self.history.append((t, list(positions)))

    def _targets_at(self, t: float) -> Optional[List[Point]]:
        best, best_dt = None, None
        for ht, pos in self.history:
            dt = abs(ht - t)
            if best_dt is None or dt < best_dt:
                best, best_dt = pos, dt
        return best if best_dt is not None and best_dt < 0.05 else None

    def add_observation(self, frame_time: float, object_centers: Sequence[Point]) -> bool:
        """Returns True when a new homography was computed."""
        targets = self._targets_at(frame_time - LATENCY_S)
        if not targets or len(targets) != len(object_centers):
            return False

        if len(targets) == 1:
            self.pairs.append((object_centers[0], targets[0]))
        elif self.H is not None:
            mapped = cv2.perspectiveTransform(np.float32([object_centers]), self.H)[0]
            used = set()
            for cam, m in zip(object_centers, mapped):
                d = [(math.hypot(m[0] - tx, m[1] - ty), i) for i, (tx, ty) in enumerate(targets) if i not in used]
                dist, i = min(d)
                if dist < 80:
                    used.add(i)
                    self.pairs.append((cam, targets[i]))
        else:
            return False

        self._new += 1
        if len(self.pairs) >= self.min_pairs and (self.H is None or self._new >= self.refit_every):
            self._new = 0
            return self._fit()
        return False

    def _spread_ok(self, scr: np.ndarray) -> bool:
        return (np.ptp(scr[:, 0]) > 0.35 * self.screen_w) and (np.ptp(scr[:, 1]) > 0.3 * self.screen_h)

    def check(self, frame_time: float, object_centers: Sequence[Point], to_screen) -> Optional[float]:
        """Watches a mapping that is in use (e.g. from calibration.json): median distance between
        where the mapping puts the seen object and where the target really was. Returns the median
        once enough samples exist (None before). Large values = the mapping is wrong."""
        targets = self._targets_at(frame_time - LATENCY_S)
        if not targets or len(targets) != 1 or len(object_centers) != 1:
            return None
        sx, sy = to_screen(object_centers[0])
        self._check.append(math.hypot(sx - targets[0][0], sy - targets[0][1]))
        if len(self._check) < 25:
            return None
        return float(np.median(self._check))

    def reset_check(self) -> None:
        self._check.clear()

    @property
    def roi_ready(self) -> bool:
        """True once the targets have covered most of the screen: only then is the mapping good
        enough at the screen corners to define the projected area."""
        return self.H is not None and self._wide

    def _fit(self) -> bool:
        cam = np.float32([p[0] for p in self.pairs])
        scr = np.float32([p[1] for p in self.pairs])
        if not self._spread_ok(scr):
            return False
        self._wide = (np.ptp(scr[:, 0]) > 0.7 * self.screen_w) and (np.ptp(scr[:, 1]) > 0.65 * self.screen_h)
        if self._wide:
            H, inliers = cv2.findHomography(cam, scr, cv2.RANSAC, 25.0)
        else:
            # Points still in a small area: a full perspective fit can be far off at the corners;
            # an affine fit (no perspective) is much steadier there.
            A, inliers = cv2.estimateAffine2D(cam, scr, method=cv2.RANSAC, ransacReprojThreshold=25.0)
            H = None if A is None else np.vstack([A, [0.0, 0.0, 1.0]])
        if H is None or inliers is None or inliers.sum() < 0.6 * len(cam):
            return False
        mask = inliers.ravel() > 0
        projected = cv2.perspectiveTransform(cam[mask].reshape(-1, 1, 2), H).reshape(-1, 2)
        self.error = float(np.mean(np.linalg.norm(projected - scr[mask], axis=1)))
        self.H = H
        return True
