"""Robust game detector: finds the laser, ignores edges, text, bright frame and static spots."""
import unittest

import cv2
import numpy as np

from tests import projection_sim as ps
from vision.robust_detector import RobustAutoSceneDetector

BG, OBJ, HUD = (0, 100, 45), (0, 215, 255), (0, 215, 90)


def screen():
    w, h = ps.SCREEN_SIZE
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = BG
    cv2.circle(img, (500, 400), 45, OBJ, -1)
    cv2.putText(img, "LASER DETECTED  SCORE 300", (w - 560, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, HUD, 2)
    cv2.rectangle(img, (300, 20), (900, 28), HUD, -1)
    return img


def view(laser_screen, seed, frame_glare=True):
    cam = ps.screen_to_camera(laser_screen) if laser_screen else None
    fr = ps.camera_view(screen(), laser_cam=cam, laser_power=0.6, seed=seed)
    if frame_glare:
        f = fr.astype(np.float32)
        m = np.zeros(fr.shape[:2], np.uint8)
        cv2.fillConvexPoly(m, ps.QUAD.astype(np.int32), 255)
        ring = (cv2.dilate(m, np.ones((41, 41), np.uint8)) > 0) & ~(m > 0)
        f[ring] = 0.55 * f[ring] + 0.45 * np.array([90, 185, 140], np.float32)
        cv2.circle(f, (1168, 66), 6, (235, 235, 235), -1)      # lamp glint on the frame
        cv2.line(f, (160, 96), (1140, 80), (200, 230, 200), 2)  # bright thin frame edge
        fr = np.clip(f, 0, 255).astype(np.uint8)
    return fr


class FakeClock:
    """60 fps game clock, so slow test machines do not trigger the static-spot rule."""
    def __init__(self):
        import vision.robust_detector as rd
        self.t = 0.0
        self.rd = rd
        self.real = rd.time.monotonic
        rd.time.monotonic = self

    def __call__(self):
        self.t += 1 / 60
        return self.t

    def restore(self):
        self.rd.time.monotonic = self.real


def make():
    det = RobustAutoSceneDetector(ps.CAMERA_SIZE)
    det.set_roi(ps.QUAD + np.float32([[-14, -14], [14, -14], [14, 14], [-14, 14]]))   # roi a bit too big
    return det


class TestRobust(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()

    def tearDown(self):
        self.clock.restore()

    def test_no_false_laser(self):
        det = make()
        found = [det.process(view(None, i)).laser for i in range(40)]
        self.assertTrue(all(f is None for f in found), [f for f in found if f])

    def test_finds_laser(self):
        det = make()
        for i in range(25):
            r = det.process(view((900, 600), i))
        cam = ps.screen_to_camera((900, 600))
        self.assertIsNotNone(r.laser)
        self.assertLess(np.hypot(r.laser[0] - cam[0], r.laser[1] - cam[1]), 3)

    def test_laser_on_object(self):
        det = make()
        for i in range(25):
            r = det.process(view((500, 400), i))
        self.assertTrue(r.on_object)

    def test_polygon_list_exclusion(self):
        det = make()
        cam = ps.screen_to_camera((900, 600))
        box = [(cam[0] - 30, cam[1] - 30), (cam[0] + 30, cam[1] - 30), (cam[0] + 30, cam[1] + 30), (cam[0] - 30, cam[1] + 30)]
        det.set_exclusion([box, [(0, 0), (20, 0), (20, 20), (0, 20)]])
        for i in range(25):
            r = det.process(view((900, 600), i))
        self.assertIsNone(r.laser)

    def test_static_spot_gets_ignored(self):
        det = make()
        det.STATIC_SECONDS = 0.2
        for i in range(40):
            r = det.process(view((900, 600), i))
        self.assertIsNone(r.laser)


if __name__ == "__main__":
    unittest.main()
