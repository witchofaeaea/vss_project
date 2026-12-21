"""Scene detection for the projected game: BACKGROUND, OBJECT (target) and LASER.

Why the old red mask only worked on black:
  It looked for "red and bright" pixels. Over a projected colour the camera sees projector light
  + laser light together, so the spot is no longer "red on black": on bright areas it washes out,
  on red areas the target itself looks like a laser.

How this module works instead:
  1. The game projects only two colours, both with a ZERO red channel:
       BACKGROUND (dark navy) and OBJECT (bright cyan). See game/settings.py.
  2. Colour calibration (a few frames before each round): the game projects each colour full
     screen and the camera records how it really looks, per pixel. This captures the projector ->
     camera colour difference (colour shift, crosstalk into red, vignetting, ambient light).
  3. Every frame:
       object vs background -> nearest reference in GREEN+BLUE only (the red laser barely changes
                               these two channels, so a laser spot does not break the object).
       laser                -> RED rises above the envelope = max(ref_bg, ref_obj) for that pixel,
                               i.e. above the brightest red the projector itself can make there.
                               Works on background, on the object and on object edges.
     Pixels outside the projected area (found automatically during calibration) are ignored.
  4. References follow slow light changes (auto exposure drift, room light) with a small
     running average on pixels that are clearly background / clearly object.
"""
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

Point = Tuple[float, float]


class CalibrationError(RuntimeError):
    """Colour calibration could not build a usable model (message says why)."""


@dataclass
class DetectorConfig:
    scale: float = 0.5            # processing resolution = camera resolution * scale
    ref_blur: int = 9             # median blur of the references (removes a laser spot seen during calibration)
    roi_min_diff: int = 40        # G+B difference (bg vs obj) for a pixel to count as "projected area"
    roi_erode: int = 3            # processing px removed from the projected-area border
    min_roi_fraction: float = 0.05
    laser_rise: int = 45          # min red rise above the envelope (0-255)
    laser_gap: int = 30           # red rise must beat green/blue rise by this much (or be a saturated core)
    laser_r_min: int = 110        # absolute red minimum
    laser_core: int = 245         # all channels >= this = saturated laser centre
    laser_max_area: int = 400     # processing px; bigger red areas are not a laser spot
    refine_radius: int = 12       # full-res px window for the sub-pixel centroid
    noise_k: float = 4.0          # laser_rise is raised to noise_k * red noise if the camera is noisy
    laser_rise_max: int = 80      # ... but never above this (a too high threshold = laser never found)
    object_min_area: int = 60     # processing px
    object_edge_tolerance: float = 3.0  # processing px: laser this close outside an object still counts
    update_every: int = 6         # frames between reference updates (0 = never)
    update_alpha: float = 0.05
    update_max_diff: int = 30     # only pixels this close to their reference are learned


@dataclass
class ColorModel:
    ref_bg: np.ndarray            # uint8 HxWx3 (processing res, BGR): how BACKGROUND looks to the camera
    ref_obj: np.ndarray           # same for OBJECT
    roi: np.ndarray               # uint8 0/255: projected area
    frame_size: Tuple[int, int]   # full camera (w, h)
    laser_rise: int
    quad: Optional[np.ndarray] = None   # 4x2 float32 projected-screen corners in camera px (TL, TR, BR, BL)

    def warnings(self) -> List[str]:
        out = []
        r_obj = float(np.median(self.ref_obj[..., 2][self.roi > 0]))
        if r_obj > 170:
            out.append(f"Object colour has high red in the camera ({r_obj:.0f}); lower the exposure.")
        return out


@dataclass
class SceneObject:
    center: Point                 # full camera px
    radius: float                 # equivalent radius sqrt(area / pi), full camera px
    area: float                   # full camera px^2
    contour: np.ndarray           # processing px


@dataclass
class SceneResult:
    laser: Optional[Point]        # full camera px, or None
    objects: List[SceneObject]
    laser_object: Optional[int]   # index into objects when the laser is on an object
    laser_ratio: Optional[float]  # laser distance from object centre / object radius (0 = centre)
    object_mask: np.ndarray       # processing res, bool (for the debug view)
    laser_mask: np.ndarray

    @property
    def on_object(self) -> bool:
        return self.laser_object is not None


# ---------------------------------------------------------------- calibration

def _median_frame(frames: Sequence[np.ndarray], size: Tuple[int, int]) -> Tuple[np.ndarray, np.ndarray]:
    """Per-pixel median over time (a moving laser spot drops out) + the resized stack.

    Frames taken while the projector was still changing colour (projector/camera delay) are
    dropped: they differ a lot from the median and would make the noise estimate huge."""
    stack = np.stack([cv2.resize(f, size, interpolation=cv2.INTER_AREA) for f in frames])
    median = np.median(stack, axis=0)
    dist = np.abs(stack.astype(np.float32) - median).mean(axis=(1, 2, 3))
    keep = dist <= max(6.0, 2.0 * float(np.median(dist)) + 3.0)
    if keep.sum() >= 2:
        stack = stack[keep]
        median = np.median(stack, axis=0)
    return median.astype(np.uint8), stack


def order_corners(points: np.ndarray) -> np.ndarray:
    """Any 4 points -> (top-left, top-right, bottom-right, bottom-left)."""
    pts = np.asarray(points, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    d = pts[:, 0] - pts[:, 1]
    return np.array([pts[np.argmin(s)], pts[np.argmax(d)], pts[np.argmax(s)], pts[np.argmin(d)]], np.float32)


def build_color_model(bg_frames: Sequence[np.ndarray], obj_frames: Sequence[np.ndarray],
                      config: Optional[DetectorConfig] = None) -> ColorModel:
    """bg_frames: camera frames while the whole screen shows BACKGROUND; obj_frames: same for OBJECT."""
    cfg = config or DetectorConfig()
    if not bg_frames or not obj_frames:
        raise CalibrationError("No camera frames were captured during colour calibration.")

    full_h, full_w = bg_frames[0].shape[:2]
    size = (max(8, int(round(full_w * cfg.scale))), max(8, int(round(full_h * cfg.scale))))

    ref_bg, _ = _median_frame(bg_frames, size)
    ref_obj, obj_stack = _median_frame(obj_frames, size)
    if cfg.ref_blur >= 3:
        ref_bg = cv2.medianBlur(ref_bg, cfg.ref_blur | 1)
        ref_obj = cv2.medianBlur(ref_obj, cfg.ref_blur | 1)

    # Projected area = where switching the projector from BACKGROUND to OBJECT changes the image.
    diff = cv2.absdiff(ref_obj, ref_bg).astype(np.int16)
    changed = ((diff[..., 0] + diff[..., 1]) > cfg.roi_min_diff).astype(np.uint8) * 255
    changed = cv2.morphologyEx(changed, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(changed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        raise CalibrationError("The camera does not see the projection change (is the camera aimed at the screen?).")
    biggest = max(contours, key=cv2.contourArea)
    hull = cv2.convexHull(biggest)
    roi = np.zeros(changed.shape, np.uint8)
    cv2.drawContours(roi, [hull], -1, 255, thickness=cv2.FILLED)
    if cfg.roi_erode > 0:
        roi = cv2.erode(roi, np.ones((2 * cfg.roi_erode + 1,) * 2, np.uint8))
    if cv2.countNonZero(roi) < cfg.min_roi_fraction * roi.size:
        raise CalibrationError("Projected area is too small in the camera image.")

    inside = roi > 0
    contrast = float(np.median((diff[..., 0] + diff[..., 1])[inside]))
    if contrast < cfg.roi_min_diff * 1.5:
        raise CalibrationError(f"Object and background look too similar to the camera (contrast {contrast:.0f}).")

    # Camera red noise while the OBJECT colour is shown -> laser threshold never below the noise.
    red_std = obj_stack[..., 2].astype(np.float32).std(axis=0)
    noise = float(np.percentile(red_std[inside], 95)) if len(obj_stack) > 2 else 0.0
    laser_rise = int(min(cfg.laser_rise_max, max(cfg.laser_rise, cfg.noise_k * noise)))

    quad = None
    approx = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True)
    if len(approx) == 4:
        sx, sy = full_w / size[0], full_h / size[1]
        pts = approx.reshape(4, 2).astype(np.float32)
        pts[:, 0] = (pts[:, 0] + 0.5) * sx - 0.5
        pts[:, 1] = (pts[:, 1] + 0.5) * sy - 0.5
        quad = order_corners(pts)

    return ColorModel(ref_bg=ref_bg, ref_obj=ref_obj, roi=roi, frame_size=(full_w, full_h),
                      laser_rise=laser_rise, quad=quad)


# ---------------------------------------------------------------- detection

class SceneDetector:
    def __init__(self, model: ColorModel, config: Optional[DetectorConfig] = None):
        self.config = config or DetectorConfig()
        self.model = model
        self._ref_bg_f = model.ref_bg.astype(np.float32)
        self._ref_obj_f = model.ref_obj.astype(np.float32)
        self._frames = 0
        self._exclude = None
        self._ellipse3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        self._ellipse7 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        self._refresh()

    def _refresh(self) -> None:
        bg, obj = self.model.ref_bg, self.model.ref_obj
        self._bg_gb = bg[..., :2].astype(np.int16)
        self._obj_gb = obj[..., :2].astype(np.int16)
        env = np.maximum(bg, obj)
        self._env = env.astype(np.int16)
        w, h = self.model.frame_size
        self._env_r_full = cv2.resize(env[..., 2], (w, h), interpolation=cv2.INTER_LINEAR).astype(np.int16)
        self._roi = self.model.roi > 0
        if getattr(self, "_exclude", None) is not None:
            self._roi &= ~self._exclude

    def set_exclusion(self, polygon) -> None:
        """Ignore a screen area (camera px polygon, full res), e.g. the projected camera preview,
        which shows the laser again and would be detected a second time. None = clear."""
        self._exclude = None
        if polygon is not None:
            sx = self.proc_size[0] / self.model.frame_size[0]
            sy = self.proc_size[1] / self.model.frame_size[1]
            pts = np.round(np.asarray(polygon, np.float32) * (sx, sy)).astype(np.int32)
            mask = np.zeros(self.model.roi.shape, np.uint8)
            cv2.fillConvexPoly(mask, pts, 255)
            mask = cv2.dilate(mask, np.ones((7, 7), np.uint8))
            self._exclude = mask > 0
        self._refresh()

    @property
    def proc_size(self) -> Tuple[int, int]:
        h, w = self.model.roi.shape
        return w, h

    def process(self, frame: np.ndarray) -> SceneResult:
        cfg = self.config
        pw, ph = self.proc_size
        fh, fw = frame.shape[:2]
        if (fw, fh) != self.model.frame_size:
            frame = cv2.resize(frame, self.model.frame_size, interpolation=cv2.INTER_AREA)
            fw, fh = self.model.frame_size
        sx, sy = fw / pw, fh / ph
        small = frame if (fw, fh) == (pw, ph) else cv2.resize(frame, (pw, ph), interpolation=cv2.INTER_AREA)
        s = small.astype(np.int16)

        # --- object vs background (green + blue only)
        gb = s[..., :2]
        d_obj = np.abs(gb - self._obj_gb).sum(axis=2)
        d_bg = np.abs(gb - self._bg_gb).sum(axis=2)
        obj_mask = (d_obj < d_bg) & self._roi

        # --- laser: red above what the projector can produce here
        rise = s - self._env
        rise_r = rise[..., 2]
        rise_gb = np.maximum(rise[..., 0], rise[..., 1])
        core = small.min(axis=2) >= cfg.laser_core
        laser_mask = (self._roi & (rise_r > self.model.laser_rise) & (s[..., 2] >= cfg.laser_r_min)
                      & (((rise_r - rise_gb) > cfg.laser_gap) | core))

        laser_pt_proc = self._pick_laser(laser_mask, rise_r)
        laser = None
        if laser_pt_proc is not None:
            laser = self._refine(frame, ((laser_pt_proc[0] + 0.5) * sx - 0.5, (laser_pt_proc[1] + 0.5) * sy - 0.5))

        objects = self._objects(obj_mask, sx, sy)
        laser_object, laser_ratio = self._laser_on(laser, objects, sx, sy)

        self._frames += 1
        if cfg.update_every and self._frames % cfg.update_every == 0:
            self._update_refs(small, obj_mask, laser_mask, d_obj, d_bg)

        return SceneResult(laser=laser, objects=objects, laser_object=laser_object, laser_ratio=laser_ratio,
                           object_mask=obj_mask, laser_mask=laser_mask)

    def _objects(self, obj_mask, sx, sy) -> List[SceneObject]:
        cfg = self.config
        obj_u8 = cv2.morphologyEx(obj_mask.astype(np.uint8) * 255, cv2.MORPH_OPEN, self._ellipse3)
        contours, _ = cv2.findContours(obj_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        objects: List[SceneObject] = []
        for c in contours:
            area = cv2.contourArea(c)
            if area < cfg.object_min_area:
                continue
            m = cv2.moments(c)
            if m["m00"] <= 0:
                continue
            cx, cy = m["m10"] / m["m00"], m["m01"] / m["m00"]
            full_area = area * sx * sy
            objects.append(SceneObject(center=((cx + 0.5) * sx - 0.5, (cy + 0.5) * sy - 0.5),
                                       radius=float(np.sqrt(full_area / np.pi)), area=full_area, contour=c))
        return objects

    def _laser_on(self, laser, objects, sx, sy):
        if laser is None or not objects:
            return None, None
        lp = ((laser[0] + 0.5) / sx - 0.5, (laser[1] + 0.5) / sy - 0.5)
        best, best_d = None, -self.config.object_edge_tolerance
        for i, ob in enumerate(objects):
            d = cv2.pointPolygonTest(ob.contour, (float(lp[0]), float(lp[1])), True)
            if d >= best_d:
                best, best_d = i, d
        if best is None:
            return None, None
        ob = objects[best]
        return best, float(np.hypot(laser[0] - ob.center[0], laser[1] - ob.center[1]) / max(ob.radius, 1e-6))

    def _pick_laser(self, laser_mask: np.ndarray, rise_r: np.ndarray, inside=None) -> Optional[Point]:
        """Strongest spot of laser size. inside: the spot centre must lie in this mask."""
        if not laser_mask.any():
            return None
        m = cv2.dilate(laser_mask.astype(np.uint8), self._ellipse3)   # joins a white core with its red halo
        count, labels, stats, centroids = cv2.connectedComponentsWithStats(m, connectivity=8)
        if count <= 1:
            return None
        strength = np.bincount(labels.ravel(), weights=np.clip(rise_r, 0, None).ravel() * laser_mask.ravel(),
                               minlength=count)
        best, best_s = None, 0.0
        for i in range(1, count):
            if stats[i, cv2.CC_STAT_AREA] > self.config.laser_max_area:
                continue
            if inside is not None:
                cx, cy = centroids[i]
                if not inside[min(inside.shape[0] - 1, int(cy)), min(inside.shape[1] - 1, int(cx))]:
                    continue
            if strength[i] > best_s:
                best, best_s = i, strength[i]
        if best is None:
            return None
        sel = (labels == best) & laser_mask
        w = np.clip(rise_r, 0, None)[sel].astype(np.float64)
        if w.sum() <= 0:
            return float(centroids[best][0]), float(centroids[best][1])
        ys, xs = np.nonzero(sel)
        return float((w * xs).sum() / w.sum()), float((w * ys).sum() / w.sum())

    def _refine(self, frame: np.ndarray, guess: Point) -> Point:
        """Weighted centroid of the red rise in a small full-resolution window."""
        r = self.config.refine_radius
        h, w = frame.shape[:2]
        x0, y0 = max(0, int(guess[0]) - r), max(0, int(guess[1]) - r)
        x1, y1 = min(w, int(guess[0]) + r + 1), min(h, int(guess[1]) + r + 1)
        if x1 <= x0 or y1 <= y0:
            return guess
        red = frame[y0:y1, x0:x1, 2].astype(np.int16)
        weight = np.clip(red - self._env_r_full[y0:y1, x0:x1] - self.model.laser_rise // 2, 0, None).astype(np.float32)
        total = float(weight.sum())
        if total <= 0:
            return guess
        ys, xs = np.mgrid[y0:y1, x0:x1]
        return float((weight * xs).sum() / total), float((weight * ys).sum() / total)

    def _update_refs(self, small, obj_mask, laser_mask, d_obj, d_bg) -> None:
        cfg = self.config
        keep_out = cv2.dilate(laser_mask.astype(np.uint8), self._ellipse7, iterations=2) > 0
        base = self._roi & ~keep_out
        bg_upd = (base & ~obj_mask & (d_bg < cfg.update_max_diff)).astype(np.uint8)
        obj_upd = (base & obj_mask & (d_obj < cfg.update_max_diff)).astype(np.uint8)
        cv2.accumulateWeighted(small, self._ref_bg_f, cfg.update_alpha, mask=bg_upd)
        cv2.accumulateWeighted(small, self._ref_obj_f, cfg.update_alpha, mask=obj_upd)
        self.model.ref_bg = np.clip(self._ref_bg_f + 0.5, 0, 255).astype(np.uint8)
        self.model.ref_obj = np.clip(self._ref_obj_f + 0.5, 0, 255).astype(np.uint8)
        self._refresh()


def debug_image(result: SceneResult, roi: np.ndarray) -> np.ndarray:
    """RGB image of the classification for an on-screen debug panel.

    Uses only colours with a zero red channel, so the panel itself can never look like a laser
    to the camera when it is projected."""
    h, w = roi.shape
    img = np.zeros((h, w, 3), np.uint8)
    img[roi > 0] = (0, 14, 32)
    img[result.object_mask] = (0, 110, 150)
    img[result.laser_mask] = (0, 255, 90)
    return img


# ---------------------------------------------------------------- calibration-free detection

@dataclass
class AutoModel:
    """Minimal model of the auto detector (same fields the game reads from ColorModel)."""
    roi: np.ndarray
    frame_size: Tuple[int, int]
    laser_rise: int
    quad: Optional[np.ndarray] = None


class AutoSceneDetector(SceneDetector):
    """Same output as SceneDetector, but with NO calibration flashes.

    It learns the projector -> camera colour relation from the live game picture, every frame:
      * object vs background: the green channel has two groups (dark background, bright cyan
        objects); Otsu's method finds the split between them.
      * for each group the camera red is almost a straight line of green, R = a*G + c
        (crosstalk + ambient + vignetting); a and c are fitted on the frame itself.
      * laser = red clearly above the red that line predicts for that pixel.
    Fits are averaged over frames, so a few odd frames do not matter.
    The projected area is unknown until set_roi() is called (calibration.json or the learned
    homography); before that the whole image is used.
    """

    def __init__(self, frame_size: Tuple[int, int], config: Optional[DetectorConfig] = None):
        self.config = config or DetectorConfig()
        w, h = frame_size
        pw, ph = max(8, int(round(w * self.config.scale))), max(8, int(round(h * self.config.scale)))
        self.model = AutoModel(roi=np.full((ph, pw), 255, np.uint8), frame_size=(w, h),
                               laser_rise=self.config.laser_rise)
        self._exclude = None
        self._frames = 0
        self._ellipse3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        self._ellipse7 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        self._split: Optional[float] = None
        self._b_split: Optional[float] = None
        self._fit = {0: None, 1: None}       # class -> (a, c)
        self._near_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (51, 51))
        self._refresh()

    def _refresh(self) -> None:
        self._roi = self.model.roi > 0
        if self._exclude is not None:
            self._roi &= ~self._exclude

    def set_roi(self, polygon) -> None:
        """Projected area as a camera px polygon (full res). None = whole image."""
        roi = np.zeros(self.model.roi.shape, np.uint8)
        if polygon is None:
            roi[:] = 255
        else:
            sx = self.proc_size[0] / self.model.frame_size[0]
            sy = self.proc_size[1] / self.model.frame_size[1]
            pts = np.round(np.asarray(polygon, np.float32) * (sx, sy)).astype(np.int32)
            cv2.fillConvexPoly(roi, pts, 255)
            roi = cv2.erode(roi, np.ones((2 * self.config.roi_erode + 1,) * 2, np.uint8))
        self.model.roi = roi
        self.model.quad = None if polygon is None else np.asarray(polygon, np.float32)
        self._refresh()

    @staticmethod
    def _robust_line(g: np.ndarray, r: np.ndarray):
        if g.size < 30 or np.ptp(g) < 1:
            return (0.0, float(np.median(r))) if r.size else None
        a, c = np.polyfit(g, r, 1)
        for _ in range(2):
            res = r - (a * g + c)
            mad = np.median(np.abs(res)) * 1.4826 + 1.0
            keep = np.abs(res) < 3 * mad
            if keep.sum() < 30 or np.ptp(g[keep]) < 1:
                break
            a, c = np.polyfit(g[keep], r[keep], 1)
        return float(a), float(c)

    def _blend(self, key, new, alpha=0.3):
        old = self._fit[key]
        self._fit[key] = new if old is None else tuple(o + alpha * (n - o) for o, n in zip(old, new))

    def process(self, frame: np.ndarray) -> SceneResult:
        cfg = self.config
        pw, ph = self.proc_size
        fh, fw = frame.shape[:2]
        if (fw, fh) != self.model.frame_size:
            frame = cv2.resize(frame, self.model.frame_size, interpolation=cv2.INTER_AREA)
            fw, fh = self.model.frame_size
        sx, sy = fw / pw, fh / ph
        small = cv2.resize(frame, (pw, ph), interpolation=cv2.INTER_AREA)
        g = small[..., 1]
        r = small[..., 2].astype(np.float32)
        roi = self._roi
        roi_known = self.model.quad is not None or not roi.all()

        # --- object = clearly blue-cyan: B - R is high. Grey/white walls (B ~ R) and the green
        #     projected background (little blue) are low, so the room around the screen does not matter.
        cyan = np.clip(small[..., 0].astype(np.int16) - small[..., 2], 0, 255).astype(np.uint8)   # blue - red
        # Objects are a few % of the image at most, so instead of Otsu: split halfway between the
        # typical level (median) and the level of the clearly blue pixels.
        c_roi = cyan[roi][::3]
        if c_roi.size > 100:
            base = float(np.median(c_roi))
            high = c_roi[c_roi > base + 25]
            if high.size > 15:
                top = float(np.percentile(high, 90))
                if top - base > 40:
                    t = 0.5 * (base + top)
                    self._split = t if self._split is None else self._split + 0.2 * (t - self._split)
        seeds = (cyan > self._split) & roi if self._split is not None else np.zeros(roi.shape, bool)
        near = cv2.dilate(seeds.astype(np.uint8), self._near_kernel) > 0

        # Final object shape from the BLUE channel: a red laser spot does not change blue, so the
        # spot cannot cut a notch into the object (cyan-ness would drop under the spot).
        area = roi if roi_known else near
        b = small[..., 0]
        b_area = b[area][::3]
        if b_area.size > 100:
            t, _ = cv2.threshold(b_area.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            lo, hi = b_area[b_area <= t], b_area[b_area > t]
            if lo.size > 30 and hi.size > 20 and float(hi.mean()) - float(lo.mean()) > 40:
                self._b_split = float(t) if self._b_split is None else self._b_split + 0.2 * (float(t) - self._b_split)
        if self._b_split is not None:
            obj_mask = (b > self._b_split) & area
        else:
            obj_mask = seeds
        obj_mask = cv2.morphologyEx(obj_mask.astype(np.uint8), cv2.MORPH_CLOSE, self._ellipse3) > 0

        # Until the projected area is known, only look around the objects: there the background is
        # surely projected background, and shots far from every target are misses anyway.
        if roi_known:
            bg_region, search = roi & ~obj_mask, roi
        else:
            bg_region, search = near & ~obj_mask, near

        # --- red-vs-green line per class (robust)
        gf = g.astype(np.float32)
        for cls, mask, step in ((0, bg_region, 3), (1, obj_mask, 1)):
            st = (slice(None, None, step), slice(None, None, step))
            gs, rs, m = gf[st], r[st], mask[st]
            if m.sum() >= (200 if cls == 0 else 40):
                fit = self._robust_line(gs[m], rs[m])
                if fit is not None:
                    self._blend(cls, fit)

        laser_mask = np.zeros(roi.shape, bool)
        rise_r = np.zeros(roi.shape, np.float32)
        if self._fit[0] is not None:
            a0, c0 = self._fit[0]
            a1, c1 = self._fit[1] if self._fit[1] is not None else (a0, c0)
            predicted = np.where(obj_mask, a1 * gf + c1, a0 * gf + c0)
            rise_r = r - predicted
            # Candidates on the WHOLE image first, so a big red thing that is only partly inside
            # the search area is still seen as big and rejected; then keep spots inside the area.
            candidates = (rise_r > self.model.laser_rise) & (r >= cfg.laser_r_min)
            laser_mask = candidates & search
            pt = self._pick_laser(candidates, rise_r, inside=search)
        else:
            pt = None

        laser = None
        if pt is not None:
            laser = ((pt[0] + 0.5) * sx - 0.5, (pt[1] + 0.5) * sy - 0.5)

        objects = self._objects(obj_mask, sx, sy)
        laser_object, laser_ratio = self._laser_on(laser, objects, sx, sy)
        self._frames += 1
        return SceneResult(laser=laser, objects=objects, laser_object=laser_object, laser_ratio=laser_ratio,
                           object_mask=obj_mask, laser_mask=laser_mask)
