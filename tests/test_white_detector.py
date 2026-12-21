"""White background + dark-blue targets: laser on white, laser on a target, no false laser
from projected text, edges or the room, and a laser held still on a target stays detected."""
import unittest

import cv2
import numpy as np

from tests import projection_sim as ps
from vision.white_detector import WhiteSceneDetector

BG, OBJ, HUD = (230, 230, 230), (0, 40, 170), (0, 60, 140)
EXPOSURE = 0.45


def screen(obj_pos=(500, 400), radius=45):
    w, h = ps.SCREEN_SIZE
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = BG
    cv2.circle(img, obj_pos, radius, OBJ, -1)
    for edge in (0.66, 0.33):
        cv2.circle(img, obj_pos, int(radius * edge), BG, 3)
    cv2.putText(img, "LASER DETECTED  SCORE 300", (w - 560, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, HUD, 2)
    cv2.putText(img, "+300", (700, 300), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (150, 170, 205), 2)
    cv2.rectangle(img, (300, 20), (900, 28), HUD, -1)
    return img


def view(laser_screen, seed, obj_pos=(500, 400), power=0.6):
    cam = ps.screen_to_camera(laser_screen) if laser_screen else None
    return ps.camera_view(screen(obj_pos), laser_cam=cam, laser_power=power, seed=seed, exposure=EXPOSURE)


class FakeClock:
    def __init__(self):
        import vision.robust_detector as rd
        import vision.white_detector as wd
        self.t = 0.0
        self.mods = (rd, wd)
        self.real = rd.time.monotonic
        for m in self.mods:
            m.time.monotonic = self

    def __call__(self):
        self.t += 1 / 60
        return self.t

    def restore(self):
        for m in self.mods:
            m.time.monotonic = self.real


def make(roi=True):
    det = WhiteSceneDetector(ps.CAMERA_SIZE)
    if roi:
        det.set_roi(ps.QUAD + np.float32([[-14, -14], [14, -14], [14, 14], [-14, 14]]))
    return det


def dist(a, b):
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


class TestWhite(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()

    def tearDown(self):
        self.clock.restore()

    def test_no_false_laser(self):
        det = make()
        found = [det.process(view(None, i)).laser for i in range(40)]
        self.assertTrue(all(f is None for f in found), [f for f in found if f])

    def test_object_found(self):
        det = make()
        for i in range(10):
            r = det.process(view(None, i))
        self.assertEqual(len(r.objects), 1)
        self.assertLess(dist(r.objects[0].center, ps.screen_to_camera((500, 400))), 4)

    def test_laser_on_white(self):
        det = make()
        for i in range(20):
            r = det.process(view((900, 600), i))
        self.assertIsNotNone(r.laser)
        self.assertLess(dist(r.laser, ps.screen_to_camera((900, 600))), 3)
        self.assertFalse(r.on_object)

    def test_laser_on_white_without_core(self):
        det = make()
        for i in range(20):
            cam = ps.screen_to_camera((900, 600))
            fr = ps.camera_view(screen(), laser_cam=cam, laser_power=0.6, seed=i, exposure=EXPOSURE, core=False)
            r = det.process(fr)
        self.assertIsNotNone(r.laser)

    def test_laser_on_object_centre_and_ring(self):
        for pos, max_ratio in (((500, 400), 0.3), ((530, 400), 0.9)):
            det = make()
            for i in range(20):
                r = det.process(view(pos, i))
            self.assertTrue(r.on_object, pos)
            self.assertEqual(len(r.objects), 1)
            self.assertLess(r.laser_ratio, max_ratio)

    def test_held_still_on_target_stays_detected(self):
        det = make()
        det.STATIC_SECONDS = 0.3          # 0.3 s = 18 frames; the test runs 60 frames
        hits = [det.process(view((500, 400), i)).on_object for i in range(60)]
        self.assertTrue(all(hits[5:]), hits)

    def test_before_roi_known_near_object(self):
        det = make(roi=False)
        for i in range(20):
            r = det.process(view((520, 400), i))
        self.assertTrue(r.on_object)

    def test_too_bright_warning(self):
        det = make()
        for i in range(5):
            det.process(ps.camera_view(screen(), seed=i, exposure=1.0))
        self.assertTrue(det.too_bright)


if __name__ == "__main__":
    unittest.main()


class TestWhiteScreenCalibration(unittest.TestCase):
    def test_dark_dot_on_white_found_with_laser_on(self):
        from game.screen_calibration import find_dot
        base = ps.camera_view(ps.flat(BG), seed=1, exposure=EXPOSURE).astype(np.int16)
        for pos in ((200, 150), (800, 450), (1300, 700)):
            img = ps.flat(BG).copy()
            cv2.circle(img, pos, 30, OBJ, -1)
            frames = [ps.camera_view(img, seed=i, exposure=EXPOSURE, laser_cam=(600, 300), laser_power=0.6)
                      .astype(np.int16) for i in range(2)]
            found = find_dot(base, frames)
            self.assertIsNotNone(found)
            self.assertLess(dist(found, ps.screen_to_camera(pos)), 1.5)
