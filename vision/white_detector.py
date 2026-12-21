"""Scene detector for blue targets on a GREEN (default) or WHITE projected background.

Green background + blue targets + red laser: each lives in its own camera channel.

Why a separate detector:
  The old detectors expect a green/navy background and cyan targets (they shape objects from the
  blue channel). On white, blue is already high everywhere, so those cues disappear.

How this one works (every frame, no calibration flashes):
  * OBJECT seeds  = clearly "blue minus green" (dark-blue target; white, grey walls, black things
                    and text in the room are ~0). A red laser does not change B or G much, so a
                    laser spot never removes a target.
  * OBJECT shape  = GREEN is low (white bg has high green, dark-blue target low green), limited to
                    the area around the seeds, then each object is filled with its convex hull
                    (targets are circles; a laser notch or ring lines cannot split them).
  * LASER         = RED clearly above the red the projector itself can make at that pixel.
                    For each class (background, object) the camera red is fitted as a line of
                    green, R = a*G + c; the prediction is the MAX of both lines, so blurred object
                    edges never look like a laser. A saturated core (R ~255 and brighter than the
                    white background in G and B too) also counts.
  * Thin things (text strokes, frame edges), too big red areas and dim screen content that never
    moves are rejected (rules from RobustAutoSceneDetector). A STRONG spot is never dropped for
    standing still, so holding the laser on a static target keeps working.

Exposure matters: white must be mid-grey in the camera (about 120-190), otherwise red has no room
to rise. `bg_level` tells the measured background level; the game prints a warning when it is too
bright (lower EXPOSURE_SCALE in game/settings.py).
"""
import time
from typing import Optional

import cv2
import numpy as np

from vision.robust_detector import RobustAutoSceneDetector
from vision.scene_detector import Point, SceneObject, SceneResult


class WhiteSceneDetector(RobustAutoSceneDetector):
    SEED_MIN = 35            # min (B - G) of a target seed, camera levels
    CORE_R = 248             # red this high ...
    CORE_ABOVE_WHITE = 12    # ... and G, B this much above the white background = saturated laser core
    STRONG_RISE = 2.0        # rise >= this * laser_rise: spot is never treated as static screen content
    TOO_BRIGHT = 205         # background green above this: camera too bright for the laser
    OPEN_SIZE = 1            # no opening: a real laser dot is only 1-2 px at processing size

    def __init__(self, frame_size, config=None):
        super().__init__(frame_size, config)
        self.model.laser_rise = 35
        self.config.laser_r_min = 90      # a dimmer laser on a lit room is still found
        self._seed_split = None
        self._g_split = None
        self.bg_level = None          # median camera green of the projected background
        self._k15 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
        self._k5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

    @property
    def too_bright(self) -> bool:
        return self.bg_level is not None and self.bg_level > self.TOO_BRIGHT

    # ------------------------------------------------------------ main
    def process(self, frame: np.ndarray) -> SceneResult:
        now = time.monotonic()
        self._dt = min(0.5, max(0.0, now - self._last_t))
        self._last_t = now

        cfg = self.config
        pw, ph = self.proc_size
        fh, fw = frame.shape[:2]
        if (fw, fh) != self.model.frame_size:
            frame = cv2.resize(frame, self.model.frame_size, interpolation=cv2.INTER_AREA)
            fw, fh = self.model.frame_size
        sx, sy = fw / pw, fh / ph
        small = cv2.resize(frame, (pw, ph), interpolation=cv2.INTER_AREA)
        b = small[..., 0]
        g = small[..., 1]
        r = small[..., 2]
        roi = self._roi
        roi_known = self.model.quad is not None or not roi.all()

        # --- objects, compared with the LOCAL background (projector hotspot / vignetting make one
        #     global threshold fail): local background = median over an area much bigger than a target
        lum = b.astype(np.int16) + g + r
        lit_vals = lum[roi][::3]
        # the dark room around the screen is not projected light: never a target
        lit = roi & (lum > 0.25 * float(np.median(lit_vals))) if lit_vals.size else roi
        bmg = (b.astype(np.int16) - g.astype(np.int16) + 255) // 2          # 0..255, signed B - G
        bmg_u8 = bmg.astype(np.uint8)
        local_bmg = self._local_background(bmg_u8)
        local_g = self._local_background(g)
        d_blue = (bmg.astype(np.int16) - local_bmg) * 2       # how much bluer than its surroundings
        d_dark = local_g.astype(np.int16) - g                  # how much less green than its surroundings
        seeds = (d_blue > self.SEED_MIN) & (d_dark > 10) & lit
        seeds = cv2.morphologyEx(seeds.astype(np.uint8), cv2.MORPH_OPEN, self._ellipse3) > 0
        near_obj = cv2.dilate(seeds.astype(np.uint8), self._k15) > 0
        near_search = cv2.dilate(seeds.astype(np.uint8), self._near_kernel) > 0

        # object shape: less green than the surroundings, by at least half of what the seeds show
        area = roi if roi_known else near_search
        if seeds.any():
            level = float(np.median(d_dark[seeds]))
            raw_obj = (d_dark > max(8.0, 0.45 * level)) & near_obj & area & lit
        else:
            raw_obj = seeds
        raw_obj = cv2.morphologyEx(raw_obj.astype(np.uint8), cv2.MORPH_CLOSE, self._ellipse3)

        objects, filled = self._hull_objects(raw_obj, seeds, sx, sy)

        # --- background region (away from object edges) and its level
        bg_region = area & ~(cv2.dilate(filled.astype(np.uint8), self._k5) > 0)
        if roi_known is False:
            bg_region &= near_search
        bg_g = g[bg_region][::3]
        white = None
        if bg_g.size > 200:
            white = float(np.percentile(bg_g, 95))
            level = float(np.median(bg_g))
            self.bg_level = level if self.bg_level is None else self.bg_level + 0.1 * (level - self.bg_level)

        # --- red = a*G + c per class, prediction = max of both lines
        gf = g.astype(np.float32)
        rf = r.astype(np.float32)
        obj_core = cv2.erode(filled.astype(np.uint8), self._k5) > 0
        for cls, mask, step in ((0, bg_region, 3), (1, obj_core, 1)):
            st = (slice(None, None, step), slice(None, None, step))
            m = mask[st]
            if m.sum() >= (200 if cls == 0 else 40):
                fit = self._robust_line(gf[st][m], rf[st][m])
                if fit is not None:
                    self._blend(cls, fit)

        search = roi if roi_known else near_search
        laser_mask = np.zeros(roi.shape, bool)
        rise_r = np.zeros(roi.shape, np.float32)
        pt = None
        if self._fit[0] is not None:
            # prediction from the max-pooled GREEN too, so red and green come from the same bright
            # pixel: thin bright text strokes then do not look like extra red
            g_max = self._chan_max(frame, (pw, ph), 1)
            a0, c0 = self._clamp_line(self._fit[0])
            pred_bg = a0 * g_max + c0
            predicted = pred_bg
            if self._fit[1] is not None and filled.any():
                a1, c1 = self._clamp_line(self._fit[1])
                pred_obj = a1 * g_max + c1
                # object line ONLY on/near objects (far from them its green range means nothing);
                # there the higher of both lines (ring lines inside a target are background colour)
                near = cv2.dilate(filled.astype(np.uint8), self._k5) > 0
                predicted = np.where(near, np.maximum(pred_bg, pred_obj), pred_bg)
            # red at processing size = MAX of each 2x2 block, not the average: a real laser dot is only
            # 2-3 camera px, averaging cut its red rise to a quarter and it was never found
            rf = self._chan_max(frame, (pw, ph), 2)
            rise_r = rf - predicted
            candidates = (rise_r > self.model.laser_rise) & (rf >= cfg.laser_r_min)
            if white is not None:
                lim = min(254.0, white + self.CORE_ABOVE_WHITE)
                self._core = (rf >= self.CORE_R) & (g > lim) & (b > lim)
            else:
                self._core = None
            laser_mask = candidates & search
            pt = self._pick_laser(candidates, rise_r, inside=search)

        laser = None
        if pt is not None:
            laser = ((pt[0] + 0.5) * sx - 0.5, (pt[1] + 0.5) * sy - 0.5)

        laser_object, laser_ratio = self._laser_on(laser, objects, sx, sy)
        self._frames += 1
        return SceneResult(laser=laser, objects=objects, laser_object=laser_object, laser_ratio=laser_ratio,
                           object_mask=filled, laser_mask=laser_mask)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _clamp_line(fit):
        a, c = fit
        return min(1.5, max(0.0, a)), c

    @staticmethod
    def _chan_max(frame: np.ndarray, size, ch: int) -> np.ndarray:
        """One channel at processing size, each output pixel = brightest value of its block."""
        chan = frame[..., ch]
        fh, fw = chan.shape
        kx, ky = max(1, int(round(fw / size[0]))), max(1, int(round(fh / size[1])))
        if kx > 1 or ky > 1:
            # anchor (0, 0): output pixel (i, j) covers input block starting at (i*k, j*k)
            chan = cv2.dilate(chan, np.ones((ky, kx), np.uint8), anchor=(0, 0))
        return np.ascontiguousarray(chan[::ky, ::kx][:size[1], :size[0]]).astype(np.float32)

    # ------------------------------------------------------------ objects
    @staticmethod
    def _local_background(channel: np.ndarray) -> np.ndarray:
        """Median at quarter size (15 px there = 60 px here): a target is far smaller, so it drops out."""
        h, w = channel.shape
        q = cv2.resize(channel, (max(8, w // 4), max(8, h // 4)), interpolation=cv2.INTER_AREA)
        q = cv2.medianBlur(q, 15)
        return cv2.resize(q, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.int16)

    def _hull_objects(self, raw_obj, seeds, sx, sy):
        """Objects = components with real blue seeds, each filled with its convex hull."""
        cfg = self.config
        filled = np.zeros(raw_obj.shape, np.uint8)
        contours, _ = cv2.findContours(raw_obj, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        objects = []
        for c in contours:
            hull = cv2.convexHull(c)
            area = cv2.contourArea(hull)
            if area < cfg.object_min_area:
                continue
            one = np.zeros(raw_obj.shape, np.uint8)
            cv2.drawContours(one, [hull], -1, 1, thickness=cv2.FILLED)
            if (seeds & (one > 0)).sum() < 0.25 * area:    # dark but not blue: shadow, person, text
                continue
            if cv2.contourArea(c) < 0.6 * area:            # not a filled round blob (border strip, text line)
                continue
            if area > 0.05 * raw_obj.size:                 # far bigger than any target
                continue
            filled |= one
            m = cv2.moments(hull)
            if m["m00"] <= 0:
                continue
            cx, cy = m["m10"] / m["m00"], m["m01"] / m["m00"]
            full_area = area * sx * sy
            objects.append(SceneObject(center=((cx + 0.5) * sx - 0.5, (cy + 0.5) * sy - 0.5),
                                       radius=float(np.sqrt(full_area / np.pi)), area=full_area, contour=hull))
        return objects, filled > 0

    # ------------------------------------------------------------ laser
    def _pick_laser(self, laser_mask, rise_r, inside=None) -> Optional[Point]:
        mask = laser_mask.copy()
        if self._core is not None:
            mask |= self._core if inside is None else (self._core & inside)
        if inside is not None and self.BORDER_GUARD > 0:
            k = np.ones((2 * self.BORDER_GUARD + 1,) * 2, np.uint8)
            mask &= cv2.erode(inside.astype(np.uint8), k) > 0

        if self.OPEN_SIZE > 1:
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (self.OPEN_SIZE, self.OPEN_SIZE))
            opened = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, kernel) > 0
            if mask.any() and not opened.any():
                self._reject("thin edge/text")
            mask = opened

        rise = np.clip(rise_r, 0, None)
        strong = rise >= self.STRONG_RISE * self.model.laser_rise
        if self._core is not None:
            strong |= self._core

        # weak spots that stay for a long time = screen content; strong spots are always kept
        flagged = cv2.dilate(mask.astype(np.uint8), self._ellipse3) > 0
        self._hot = np.where(flagged, self._hot + self._dt, np.maximum(self._hot - 2 * self._dt, 0.0))
        if not mask.any():
            return None

        m = cv2.dilate(mask.astype(np.uint8), self._ellipse3)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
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
            is_strong = bool(strong[sel].any())
            if not is_strong and float(self._hot[sel].max()) >= self.STATIC_SECONDS:
                self._reject("static")
                continue
            ring = (cv2.dilate(comp.astype(np.uint8), ring_k) > 0) & ~comp
            is_core = bool(self._core is not None and (self._core & sel).any())
            if ring.any() and not is_core:
                if float(rise[sel].mean() - rise[ring].mean()) < self.MIN_CONTRAST:
                    self._reject("no contrast")
                    continue
            s = float(rise[sel].sum()) + (1000.0 * float((self._core & sel).sum()) if is_core else 0.0)
            if s > best_s:
                best, best_s = i, s
        if best is None:
            return None
        sel = (labels == best) & mask
        w = rise[sel].astype(np.float64) + 1.0
        ys, xs = np.nonzero(sel)
        return float((w * xs).sum() / w.sum()), float((w * ys).sum() / w.sum())
