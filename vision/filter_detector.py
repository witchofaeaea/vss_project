"""Laser detector for a camera that looks through a RED-PASS filter (red glass / red gel).

Why this exists
---------------
The colour-based detectors (`white_detector.py`, `robust_detector.py`) learn the projected picture
from the camera's GREEN and BLUE channels and only search for the laser NEAR the targets they see.
A red filter removes exactly that information: the green background and the blue targets are
invisible, the picture is almost black, no target is found, so the search area is empty and the
laser is "not detected". With the filter the problem is much easier, but it needs a different
detector:

  * Everything drawn during a round has R = 0 (game/settings.py), so through a red filter the
    projected picture is BLACK. The only strong red light left is the laser.
  * So the detector only looks at the RED channel. No colour model, no targets, no search area.
    Hits are decided from screen coordinates (camera -> screen homography from the red-dot
    calibration), exactly like the mouse mode.

How a laser spot is found (every frame, ~2 ms on a Pi 4 at 1280x720)
-------------------------------------------------------------------
  1. RED plane, 2x2 max-pooled (a real dot is only 2-3 camera px; max keeps its full height).
  2. Background = max(spatial median, learned per-pixel background):
       * spatial median (about 44 camera px): broad glare, hotspot, vignetting disappear, a small dot does not;
       * per-pixel background (first 12 frames, then slowly following): static hot pixels,
         red LEDs, red leakage of the projector disappear. A pixel that the detector currently
         follows as the laser is frozen, so a laser that stands still is NOT learned away.
  3. Candidates = red clearly above that background (`MIN_RISE`, or 8 x measured noise) AND
     bright in absolute terms (`ABS_MIN`), inside the projected area, outside excluded areas.
  4. Shape rules, judged on the blob's CORE (above half of its peak; a strong laser has a wide halo
     but a small core): too big (glare patch), too thin (edge, text), not filled (ring) are rejected.
  5. Choice: strongest blob, but a blob that continues the previous track wins unless another
     one is 3x stronger (a flash somewhere else cannot steal the laser).
  6. Gate: a NEW laser must be seen in 2 frames in a row (`LaserGate`), so single-frame sparkles
     are never reported. After a lost frame the track is held for 3 frames.
  7. Sub-pixel centre from the full-resolution red plane.

Known limit: a red light that is perfectly steady INSIDE the projected area for the whole session
(e.g. a red LED reflected in the screen) cannot be told apart from a laser that stands still.
Cover it or move it; the debug view (D key) shows what the detector sees.
"""
import time
from types import SimpleNamespace
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

from vision.scene_detector import Point, SceneResult


class LaserGate:
    """Temporal filter shared by all detectors: a laser must be seen in `confirm` frames in a row,
    each within `max_jump` px of the previous one. A lost frame is bridged for `hold` frames."""

    def __init__(self, confirm: int = 2, hold: int = 3, max_jump: float = 260.0):
        self.confirm = max(1, int(confirm))
        self.hold = int(hold)
        self.max_jump = float(max_jump)
        self.reset()

    def reset(self) -> None:
        self.last: Optional[Point] = None
        self.streak = 0
        self.miss = 0

    @property
    def tracking(self) -> bool:
        """True while there is a track a new candidate can continue."""
        return self.last is not None and self.miss <= self.hold

    def continues(self, point: Point) -> bool:
        if not self.tracking:
            return False
        return float(np.hypot(point[0] - self.last[0], point[1] - self.last[1])) <= self.max_jump

    def update(self, point: Optional[Point]) -> Optional[Point]:
        """Feed this frame's best candidate (or None). Returns the laser position or None."""
        if point is None:
            self.miss += 1
            if self.miss > self.hold:
                self.last, self.streak = None, 0
            return None
        self.streak = self.streak + 1 if self.continues(point) else 1
        self.last, self.miss = point, 0
        return point if self.streak >= self.confirm else None


class RedFilterDetector:
    """Detects the laser in the RED channel of a camera behind a red-pass filter."""

    MIN_RISE = 35          # red must be this far above the background (camera levels 0-255)
    ABS_MIN = 45           # ... and at least this bright in absolute terms
    SIGMA_K = 8.0          # threshold is raised to this many noise sigmas if the picture is noisy
    MAX_CORE_AREA = 220    # processing px (half resolution) above 50 % of the blob's RAW peak: bigger = glare.
    MAX_CORE_AREA_SAT = 380  # ... when the peak is saturated (a strong laser blooms wider than a glare patch)
    SATURATED = 250        # raw red level counted as saturated
    MAX_BLOB_AREA = 3000   # whole blob incl. halo: a screen-wide flash is not a laser
    MIN_FILL = 0.30        # blob area / bounding box area
    MAX_ASPECT = 3.0       # bounding box ratio: edges and text lines are long and thin
    MAX_BLOBS = 40         # more candidates than this = noisy frame, nothing is reported
    WARMUP_FRAMES = 12     # frames used to learn the static background
    BG_UP = 0.04           # background follows a slow brightening ...
    BG_DOWN = 0.25         # ... and a darkening quickly
    LOCAL_KSIZE = 11       # spatial median window at QUARTER resolution (= 44 camera px), odd
    ROI_GUARD = 2          # processing px at the projected-area border that are ignored
    DOMINANCE = 3.0        # a blob far from the track must be this much stronger to take over
    STATIC_S = 1.5         # a followed spot that has not moved (STATIC_PX) for this long ...
    STATIC_PX = 2.5
    STATIC_WEIGHT = 0.25   # ... counts only this much against a new / moving candidate (a stuck glint
                           # must never keep the track away from the real laser; alone it is still reported)
    TOO_BRIGHT = 70        # median red of the (black) picture above this: leak / too much exposure
    REFINE_RADIUS = 10     # full-res px window for the sub-pixel centre

    def __init__(self, frame_size: Tuple[int, int], confirm: int = 2, hold: int = 3):
        fw, fh = frame_size
        self.frame_size = (int(fw), int(fh))
        self._pw, self._ph = self.frame_size[0] // 2, self.frame_size[1] // 2
        shape = (self._ph, self._pw)
        # `model` mirrors the few attributes the game reads from the colour detectors
        self.model = SimpleNamespace(frame_size=self.frame_size, roi=np.full(shape, 255, np.uint8), quad=None)
        self._roi = np.ones(shape, bool)
        self._exclude: Optional[np.ndarray] = None
        self._allowed = self._roi.copy()
        self._empty = np.zeros(shape, bool)
        self._k2 = np.ones((2, 2), np.uint8)
        self._k3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        self._k5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        self._bg: Optional[np.ndarray] = None
        self._warm: List[np.ndarray] = []
        self._frames = 0
        self._sigma = 2.0
        self.gate = LaserGate(confirm=confirm, hold=hold, max_jump=0.2 * self.frame_size[0])
        self._last_now: Optional[float] = None
        self._still_s = 0.0                         # how long the followed spot has stayed in place
        self._prev_point: Optional[Point] = None
        self.bg_level: Optional[float] = None
        self.reject_log = {}
        self._dbg_half = np.zeros(shape, np.uint8)
        self._dbg_mask = self._empty
        self._dbg_laser: Optional[Point] = None

    # ------------------------------------------------------------ setup
    @property
    def proc_size(self) -> Tuple[int, int]:
        return self._pw, self._ph

    @property
    def too_bright(self) -> bool:
        return self.bg_level is not None and self._frames > self.WARMUP_FRAMES and self.bg_level > self.TOO_BRIGHT

    def _poly_mask(self, polys) -> np.ndarray:
        polys = polys if (len(polys) and np.ndim(polys[0]) == 2) else [polys]
        sx, sy = self._pw / self.frame_size[0], self._ph / self.frame_size[1]
        mask = np.zeros((self._ph, self._pw), np.uint8)
        for poly in polys:
            pts = np.round(np.asarray(poly, np.float32) * (sx, sy)).astype(np.int32)
            cv2.fillConvexPoly(mask, pts, 255)
        return mask

    def _refresh(self) -> None:
        allowed = self._roi.copy()
        if self._exclude is not None:
            allowed &= ~self._exclude
        self._allowed = allowed

    def set_roi(self, polygon) -> None:
        """Projected area (4 corners in full camera px). Everything outside is ignored."""
        if polygon is None:
            self._roi = np.ones((self._ph, self._pw), bool)
        else:
            mask = self._poly_mask(polygon)
            if self.ROI_GUARD > 0:
                mask = cv2.erode(mask, np.ones((2 * self.ROI_GUARD + 1,) * 2, np.uint8))
            self._roi = mask > 0
        self.model.roi = (self._roi * 255).astype(np.uint8)
        self._refresh()

    def set_exclusion(self, polygon) -> None:
        """Area to ignore, e.g. the projected camera preview: one polygon or a list of polygons."""
        if polygon is None:
            self._exclude = None
        else:
            self._exclude = cv2.dilate(self._poly_mask(polygon), np.ones((7, 7), np.uint8)) > 0
        self._refresh()

    def reset(self) -> None:
        """Forget the learned background (new round, camera moved)."""
        self._bg, self._warm, self._frames = None, [], 0
        self._still_s, self._prev_point = 0.0, None
        self.gate.reset()

    # ------------------------------------------------------------ main
    def process(self, frame: np.ndarray, t: Optional[float] = None) -> SceneResult:
        now = time.monotonic() if t is None else float(t)
        dt = 0.0 if self._last_now is None else min(0.5, max(0.0, now - self._last_now))
        self._last_now = now
        red = frame[..., 2] if frame.ndim == 3 else frame
        if (red.shape[1], red.shape[0]) != self.frame_size:
            red = cv2.resize(red, self.frame_size, interpolation=cv2.INTER_AREA)
        pw, ph = self._pw, self._ph
        half = np.ascontiguousarray(cv2.dilate(red, self._k2, anchor=(0, 0))[::2, ::2][:ph, :pw])
        halff = half.astype(np.float32)
        self._frames += 1
        self._dbg_half = half

        local = self._local_background(half)
        if self._bg is None:
            # warm-up: only the spatial median is used, so a laser is found from the first frame on
            self._warm.append(halff)
            if len(self._warm) >= self.WARMUP_FRAMES:
                self._bg = np.median(np.stack(self._warm), axis=0).astype(np.float32)
                self._warm = []
            base = local
        else:
            base = np.maximum(local, self._bg)

        roi_vals = halff[self._roi][::7]
        if roi_vals.size:
            level = float(np.median(roi_vals))
            self.bg_level = level if self.bg_level is None else self.bg_level + 0.1 * (level - self.bg_level)

        diff = halff - base
        if self._frames % 4 == 1 and roi_vals.size:
            d = diff[self._roi][::7]
            med = float(np.median(d))
            self._sigma = max(1.0, 1.4826 * float(np.median(np.abs(d - med))))
        thr = max(float(self.MIN_RISE), self.SIGMA_K * self._sigma)

        cand = (diff > thr) & (halff >= self.ABS_MIN) & self._allowed
        chosen, chosen_mask = None, None
        if cand.any():
            chosen, chosen_mask = self._choose(cand, diff, halff, thr)
            if chosen is None:
                # second try: only the brightest core (a laser on a target that glows a little red
                # merges with the glow into one big blob; its saturated centre is still a small dot)
                peak = float(halff[cand].max())
                if peak >= 150:
                    core = cand & (halff >= max(float(self.ABS_MIN), 0.85 * peak))
                    if core.any():
                        chosen, chosen_mask = self._choose(core, diff, halff, thr)
        self._dbg_mask = cand

        point = None
        if chosen is not None:
            point = self._refine(red, chosen)
            if self._prev_point is not None and np.hypot(point[0] - self._prev_point[0],
                                                         point[1] - self._prev_point[1]) <= self.STATIC_PX:
                self._still_s += dt
            else:
                self._still_s = 0.0
            self._prev_point = point
        elif not self.gate.tracking:
            self._still_s, self._prev_point = 0.0, None
        laser = self.gate.update(point)
        self._dbg_laser = laser

        self._update_background(halff, chosen_mask)
        return SceneResult(laser=laser, objects=[], laser_object=None, laser_ratio=None,
                           object_mask=self._empty, laser_mask=cand)

    def _local_background(self, half: np.ndarray) -> np.ndarray:
        """Spatial median at quarter size (a laser dot is far smaller than the window and vanishes)."""
        small = cv2.resize(half, (max(8, self._pw // 2), max(8, self._ph // 2)), interpolation=cv2.INTER_AREA)
        small = cv2.medianBlur(small, self.LOCAL_KSIZE)
        return cv2.resize(small, (self._pw, self._ph), interpolation=cv2.INTER_LINEAR).astype(np.float32)

    # ------------------------------------------------------------ candidates
    def _reject(self, why: str) -> None:
        self.reject_log[why] = self.reject_log.get(why, 0) + 1

    def _choose(self, cand: np.ndarray, diff: np.ndarray, halff: np.ndarray, thr: float):
        merged = cv2.dilate(cand.astype(np.uint8), self._k3)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(merged, connectivity=8)
        if count - 1 > self.MAX_BLOBS:
            self._reject("noisy frame")
            return None, None
        blobs = []          # (energy, centre (half-res px), label, bbox)
        for i in range(1, count):
            x, y, w, h, area = (int(v) for v in stats[i])
            if area > self.MAX_BLOB_AREA:
                self._reject("too big (flash)")
                continue
            comp = (labels[y:y + h, x:x + w] == i) & cand[y:y + h, x:x + w]
            if not comp.any():
                continue
            d = diff[y:y + h, x:x + w]
            # Judge the CORE, not the halo. A broad glare dome leaves a small peak in `diff` (the spatial
            # median is flattened by it), so its size is measured on the RAW red: area above half of
            # the peak, in a window around the blob.
            peak_raw = float(halff[y:y + h, x:x + w][comp].max())
            floor = float(self.bg_level or 0.0)
            wy0, wy1 = max(0, y - 20), min(halff.shape[0], y + h + 20)
            wx0, wx1 = max(0, x - 20), min(halff.shape[1], x + w + 20)
            raw_core = int(((halff[wy0:wy1, wx0:wx1] - floor) >= 0.5 * (peak_raw - floor)).sum())
            limit = self.MAX_CORE_AREA_SAT if peak_raw >= self.SATURATED else self.MAX_CORE_AREA
            if raw_core > limit:
                self._reject("too big (glare)")
                continue
            core = comp & (d >= max(thr, 0.5 * float(d[comp].max())))
            core_area = int(core.sum())
            ys, xs = np.nonzero(core)
            cw, ch = int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1
            if max(cw, ch) / float(min(cw, ch)) > self.MAX_ASPECT and core_area > 3:
                self._reject("thin edge/text")
                continue
            if core_area / float(cw * ch) < self.MIN_FILL and core_area > 6:
                self._reject("not round")
                continue
            wv = d[ys, xs]
            energy = float(wv.sum())
            cx = float((wv * (xs + x)).sum() / wv.sum())
            cy = float((wv * (ys + y)).sum() / wv.sum())
            blobs.append((energy, (cx, cy), i, (x, y, w, h)))
        if not blobs:
            return None, None
        still = self.gate.tracking and self._still_s >= self.STATIC_S
        scored = []
        for b in blobs:
            follows = self.gate.tracking and self.gate.continues(self._to_full(b[1]))
            scored.append((b[0] * (self.STATIC_WEIGHT if (still and follows) else 1.0), follows, b))
        scored.sort(key=lambda e: -e[0])
        best = scored[0][2]
        if self.gate.tracking and not still and len(scored) > 1:
            near = [e for e in scored if e[1]]
            if near and not scored[0][1] and scored[0][0] < self.DOMINANCE * near[0][0]:
                best = near[0][2]                  # keep following the laser, ignore the flash
        energy, centre, label, (x, y, w, h) = best
        mask = np.zeros(cand.shape, bool)
        mask[y:y + h, x:x + w] = labels[y:y + h, x:x + w] == label
        return centre, mask

    @staticmethod
    def _to_full(p: Point) -> Point:
        return p[0] * 2 + 0.5, p[1] * 2 + 0.5

    def _refine(self, red: np.ndarray, centre_half: Point) -> Point:
        """Sub-pixel centre from the full-resolution red plane around the processing-size centre."""
        fx, fy = self._to_full(centre_half)
        r = self.REFINE_RADIUS
        x0, x1 = max(0, int(fx) - r), min(red.shape[1], int(fx) + r + 1)
        y0, y1 = max(0, int(fy) - r), min(red.shape[0], int(fy) + r + 1)
        sub = red[y0:y1, x0:x1].astype(np.float32)
        if sub.size == 0:
            return fx, fy
        w = np.clip(sub - 0.5 * float(sub.max()), 0.0, None)
        total = float(w.sum())
        if total <= 0:
            return fx, fy
        ys, xs = np.mgrid[y0:y1, x0:x1]
        return float((w * xs).sum() / total), float((w * ys).sum() / total)

    # ------------------------------------------------------------ background
    def _update_background(self, halff: np.ndarray, frozen: Optional[np.ndarray]) -> None:
        """Follows slow changes (projector warming up, ambient light). The blob that is currently
        followed as the laser is frozen, otherwise a laser that stands still would be learned away."""
        if self._bg is None:
            return
        delta = halff - self._bg
        alpha = np.where(delta > 0, self.BG_UP, self.BG_DOWN).astype(np.float32)
        if frozen is not None:
            alpha[cv2.dilate(frozen.astype(np.uint8), self._k5) > 0] = 0.0
        self._bg += alpha * delta

    # ------------------------------------------------------------ debug
    def debug_rgb(self) -> np.ndarray:
        """RGB debug panel (red channel always 0, so projecting it can never look like a laser).
        Dark teal = what the camera sees (amplified x4), bright green = laser candidates."""
        g = np.clip(self._dbg_half.astype(np.int16) * 4, 0, 255).astype(np.uint8)
        img = np.zeros(self._dbg_half.shape + (3,), np.uint8)
        img[..., 1] = g
        img[..., 2] = g // 2
        img[self._dbg_mask] = (0, 255, 60)
        if self._dbg_laser is not None:
            cx = int(self._dbg_laser[0] / 2)
            cy = int(self._dbg_laser[1] / 2)
            cv2.circle(img, (cx, cy), 8, (0, 255, 255), 1)
        return img
