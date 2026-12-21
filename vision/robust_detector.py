"""Stricter laser picking for the calibration-free game detector.

Fixes false "laser" detections on thin edges, projected text/HUD, the screen frame and other
static bright things, and also finds a saturated white laser core. Same API as AutoSceneDetector.
"""
import time
from typing import Optional

import cv2
import numpy as np

from vision.scene_detector import AutoSceneDetector, Point


class RobustAutoSceneDetector(AutoSceneDetector):
    CORE_MIN = 225          # R, G and B all above this = saturated laser core (projector cannot make it)
    BORDER_GUARD = 5        # processing px at the projected-area border that are ignored
    MAX_ASPECT = 2.6        # bounding box ratio; edges and text lines are long and thin
    MIN_FILL = 0.30         # blob area / bounding box area
    MIN_CONTRAST = 25       # red rise at the centre minus the surrounding ring
    STATIC_SECONDS = 6.0    # a candidate that never moves for this long is not a laser
    OPEN_SIZE = 3           # blobs thinner than this (processing px) are lines/text, not a laser spot

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._core = None
        self._hot = np.zeros(self.model.roi.shape, np.float32)
        self._last_t = time.monotonic()
        self._dt = 0.0
        self.reject_log = {}

    # exclusion: one polygon or a list of polygons (camera px, full res)
    def set_exclusion(self, polygon) -> None:
        self._exclude = None
        if polygon is not None:
            polys = polygon if (len(polygon) and np.ndim(polygon[0]) == 2) else [polygon]
            sx = self.proc_size[0] / self.model.frame_size[0]
            sy = self.proc_size[1] / self.model.frame_size[1]
            mask = np.zeros(self.model.roi.shape, np.uint8)
            for poly in polys:
                pts = np.round(np.asarray(poly, np.float32) * (sx, sy)).astype(np.int32)
                cv2.fillConvexPoly(mask, pts, 255)
            self._exclude = cv2.dilate(mask, np.ones((7, 7), np.uint8)) > 0
        self._refresh()

    def process(self, frame):
        now = time.monotonic()
        self._dt = min(0.5, max(0.0, now - self._last_t))
        self._last_t = now
        pw, ph = self.proc_size
        small = cv2.resize(frame, (pw, ph), interpolation=cv2.INTER_AREA)
        self._core = small.min(axis=2) >= self.CORE_MIN
        return super().process(frame)

    def _reject(self, why):
        self.reject_log[why] = self.reject_log.get(why, 0) + 1

    def _pick_laser(self, laser_mask, rise_r, inside=None) -> Optional[Point]:
        mask = laser_mask.copy()
        if self._core is not None:
            core = self._core if inside is None else (self._core & inside)
            mask |= core
        if inside is not None and self.BORDER_GUARD > 0:
            k = np.ones((2 * self.BORDER_GUARD + 1,) * 2, np.uint8)
            mask &= cv2.erode(inside.astype(np.uint8), k) > 0

        # thin lines (frame edges, text strokes) vanish here, a round laser spot stays
        if self.OPEN_SIZE > 1:
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (self.OPEN_SIZE, self.OPEN_SIZE))
            opened = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, kernel) > 0
            if mask.any() and not opened.any():
                self._reject("thin edge/text")
            mask = opened

        # static suppression: pixels flagged for a long time are screen content, not the laser
        flagged = cv2.dilate(mask.astype(np.uint8), self._ellipse3) > 0
        self._hot = np.where(flagged, self._hot + self._dt, np.maximum(self._hot - 2 * self._dt, 0.0))
        mask &= self._hot < self.STATIC_SECONDS
        if not mask.any():
            return None

        m = cv2.dilate(mask.astype(np.uint8), self._ellipse3)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        rise = np.clip(rise_r, 0, None)
        ring_k = np.ones((15, 15), np.uint8)
        best, best_s = None, 0.0
        for i in range(1, count):
            x, y, w, h, area = stats[i]
            if area > self.config.laser_max_area:
                self._reject("too big")
                continue
            if max(w, h) / max(1, min(w, h)) > self.MAX_ASPECT:
                self._reject("thin edge/text")
                continue
            if area / float(w * h) < self.MIN_FILL:
                self._reject("not round")
                continue
            comp = labels == i
            sel = comp & mask
            if not sel.any():
                continue
            ring = (cv2.dilate(comp.astype(np.uint8), ring_k) > 0) & ~comp
            if ring.any():
                contrast = float(rise[sel].mean() - rise[ring].mean())
                is_core = bool((self._core is not None) and (self._core & sel).any())
                if contrast < self.MIN_CONTRAST and not is_core:
                    self._reject("no contrast")
                    continue
            s = float(rise[sel].sum()) + 1000.0 * float((self._core is not None) and (self._core & sel).sum())
            if s > best_s:
                best, best_s = i, s
        if best is None:
            return None
        sel = (labels == best) & mask
        w = rise[sel].astype(np.float64) + 1.0
        ys, xs = np.nonzero(sel)
        return float((w * xs).sum() / w.sum()), float((w * ys).sum() / w.sum())
