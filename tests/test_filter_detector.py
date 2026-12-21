"""Tests for the red-filter laser detector (vision/filter_detector.py).

`filter_view` fakes what a camera behind a red-pass filter sees while the projector shows a picture
with R = 0: an almost black image, a little red leakage, static glare, and the laser.
"""
import unittest

import cv2
import numpy as np

from vision.filter_detector import LaserGate, RedFilterDetector

W, H = 1280, 720
QUAD = np.float32([[150, 90], [1150, 70], [1180, 650], [120, 630]])
YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)


def blob(cx, cy, sigma, amp):
    return amp * np.exp(-((XX - cx) ** 2 + (YY - cy) ** 2) / (2 * sigma ** 2))


def filter_view(laser=None, seed=0, noise=2.0, leak=8.0, glare=(), laser_amp=300.0, laser_sigma=2.5):
    """BGR frame. glare = [(cx, cy, sigma, amplitude)], laser = (x, y)."""
    rng = np.random.default_rng(seed)
    red = np.full((H, W), 5.0, np.float32)
    screen = np.zeros((H, W), np.uint8)
    cv2.fillConvexPoly(screen, np.int32(QUAD), 255)
    red += leak * (screen > 0) * (0.8 + 0.4 * XX / W)           # projector red leakage, hotspot gradient
    for cx, cy, sigma, amp in glare:
        red += blob(cx, cy, sigma, amp)
    if laser is not None:
        red += blob(laser[0], laser[1], laser_sigma, laser_amp)
    red += rng.normal(0, noise, red.shape)
    red = np.clip(red, 0, 255).astype(np.uint8)
    frame = np.zeros((H, W, 3), np.uint8)
    frame[..., 2] = red
    frame[..., 0] = frame[..., 1] = (red * 0.08).astype(np.uint8)   # Bayer leakage of red light
    return frame


def feed(det, frames_xy, fps=30.0, t0=0.0, **kw):
    """Processes one frame per position (None = no laser) at a simulated frame rate; returns the results."""
    out = []
    for i, p in enumerate(frames_xy):
        out.append(det.process(filter_view(laser=p, seed=i, **kw), t=t0 + i / fps).laser)
    return out


def warm_up(det, n=14, **kw):
    for i in range(n):
        det.process(filter_view(seed=100 + i, **kw))


class TestLaserGate(unittest.TestCase):
    def test_needs_two_frames_in_a_row(self):
        g = LaserGate(confirm=2, hold=2, max_jump=100)
        self.assertIsNone(g.update((10, 10)))
        self.assertEqual(g.update((20, 12)), (20, 12))

    def test_single_flash_is_never_reported(self):
        g = LaserGate(confirm=2, hold=2, max_jump=100)
        self.assertIsNone(g.update((10, 10)))
        self.assertIsNone(g.update(None))
        self.assertIsNone(g.update((500, 400)))     # far away: a new track, not confirmed yet

    def test_hold_bridges_a_lost_frame(self):
        g = LaserGate(confirm=2, hold=2, max_jump=100)
        g.update((10, 10))
        g.update((12, 10))
        g.update(None)
        self.assertEqual(g.update((14, 10)), (14, 10))

    def test_track_is_lost_after_hold(self):
        g = LaserGate(confirm=2, hold=1, max_jump=100)
        g.update((10, 10))
        g.update((12, 10))
        g.update(None)
        g.update(None)
        self.assertIsNone(g.update((14, 10)))       # new track must be confirmed again


class TestRedFilterDetector(unittest.TestCase):
    def setUp(self):
        self.det = RedFilterDetector((W, H))

    def test_finds_laser_accurately(self):
        warm_up(self.det)
        res = feed(self.det, [(600.3, 340.7)] * 4)
        self.assertIsNone(res[0])                   # not confirmed yet
        x, y = res[-1]
        self.assertAlmostEqual(x, 600.3, delta=1.5)
        self.assertAlmostEqual(y, 340.7, delta=1.5)

    def test_finds_laser_from_the_first_frame_on(self):
        """The laser is already on during the warm-up (nobody switches it off for us)."""
        res = feed(self.det, [(500, 300)] * 3 + [(520, 310), (540, 320), (560, 330)])
        self.assertIsNotNone(res[1])
        self.assertIsNotNone(res[-1])

    def test_no_laser_no_detection(self):
        warm_up(self.det)
        self.assertEqual(feed(self.det, [None] * 30), [None] * 30)

    def test_broad_glare_is_ignored(self):
        glare = [(700, 400, 30, 120.0)]
        warm_up(self.det, glare=glare)
        res = feed(self.det, [None] * 10, glare=glare)
        self.assertEqual(res, [None] * 10)
        res = feed(self.det, [(300, 200)] * 4, glare=glare)
        self.assertIsNotNone(res[-1])
        self.assertAlmostEqual(res[-1][0], 300, delta=2)

    def test_static_small_glint_is_learned_and_ignored(self):
        glint = [(800, 300, 2.0, 220.0)]           # a red LED reflection, same place every frame
        warm_up(self.det, glare=glint)
        self.assertEqual(feed(self.det, [None] * 10, glare=glint), [None] * 10)
        res = feed(self.det, [(300, 500)] * 4, glare=glint)
        self.assertAlmostEqual(res[-1][0], 300, delta=2)
        self.assertAlmostEqual(res[-1][1], 500, delta=2)

    def test_one_frame_sparkle_is_not_reported(self):
        warm_up(self.det)
        frames = [None] * 5
        res = []
        for i in range(12):
            glare = [(400 + 50 * i, 300, 2.0, 250.0)] if i == 6 else []   # one frame only
            res.append(self.det.process(filter_view(laser=None, seed=i, glare=glare)).laser)
        self.assertEqual(res, [None] * 12)

    def test_flash_does_not_steal_a_tracked_laser(self):
        warm_up(self.det)
        feed(self.det, [(300, 300), (305, 300), (310, 300)])
        # weaker flash elsewhere in one frame while the laser continues
        frame = filter_view(laser=(315, 300), seed=7, glare=[(900, 500, 2.5, 150.0)])
        got = self.det.process(frame).laser
        self.assertIsNotNone(got)
        self.assertAlmostEqual(got[0], 315, delta=2)

    def test_laser_standing_still_is_not_learned_away(self):
        warm_up(self.det)
        res = feed(self.det, [(640, 360)] * 200)
        self.assertEqual(sum(r is not None for r in res[2:]), 198)

    def test_fast_laser_movement_is_followed(self):
        warm_up(self.det)
        path = [(200 + 90 * i, 300 + 10 * i) for i in range(10)]    # 90 px per frame
        res = feed(self.det, path)
        self.assertGreaterEqual(sum(r is not None for r in res), 8)

    def test_roi_and_exclusion(self):
        self.det.set_roi(QUAD)
        self.det.set_exclusion(np.float32([[900, 450], [1100, 450], [1100, 620], [900, 620]]))
        warm_up(self.det)
        self.assertEqual(feed(self.det, [(30, 30)] * 4), [None] * 4)         # outside the projected area
        self.assertEqual(feed(self.det, [(1000, 540)] * 4), [None] * 4)      # inside the excluded preview
        self.assertIsNotNone(feed(self.det, [(500, 300)] * 4)[-1])

    def test_laser_in_a_dim_picture(self):
        warm_up(self.det)
        res = feed(self.det, [(600, 340)] * 4, laser_amp=90.0)               # weak laser (far / short exposure)
        self.assertIsNotNone(res[-1])

    def test_big_red_area_is_not_a_laser(self):
        glare = [(600, 340, 20, 200.0)]                                       # sudden big red patch
        warm_up(self.det)
        self.assertEqual(feed(self.det, [None] * 6, glare=glare), [None] * 6)

    def test_stuck_glint_does_not_keep_the_laser_away(self):
        """A bright spot that appeared after the warm-up and never moves, then the real laser comes on."""
        glint = [(800, 300, 2.0, 255.0)]
        warm_up(self.det)
        res = feed(self.det, [None] * 90, glare=glint)                       # 3 s: glint is followed
        self.assertAlmostEqual(res[-1][0], 800, delta=2)
        # real laser (as strong as the glint) switches on somewhere else
        res = feed(self.det, [(300, 500)] * 8, t0=3.0, glare=glint)
        self.assertAlmostEqual(res[-1][0], 300, delta=2)

    def test_strong_laser_with_a_wide_halo_is_still_found(self):
        """Saturated laser: tiny core, but a halo far above the threshold over a wide area."""
        warm_up(self.det)
        res = feed(self.det, [(600, 340)] * 4, laser_amp=900.0, laser_sigma=9.0)
        self.assertIsNotNone(res[-1])
        self.assertAlmostEqual(res[-1][0], 600, delta=2)

    def test_too_bright_warning(self):
        warm_up(self.det, n=16, leak=120.0)
        self.assertTrue(self.det.too_bright)

    def test_debug_image_never_contains_red(self):
        warm_up(self.det)
        feed(self.det, [(600, 340)] * 3)
        img = self.det.debug_rgb()
        self.assertEqual(int(img[..., 0].max()), 0)


if __name__ == "__main__":
    unittest.main()
