"""Green background + blue targets (default palette): laser on the background, laser on a target,
weak laser, lit room, a camera with a strong colour cast, no false laser from text/edges."""
import unittest

import cv2
import numpy as np

from tests import projection_sim as ps
from tests.test_white_detector import FakeClock, dist
from vision.white_detector import WhiteSceneDetector

BG, OBJ, HUD, FX = (0, 140, 40), (0, 40, 220), (0, 45, 10), (0, 55, 12)


def screen(obj_pos=(500, 400), radius=45):
    w, h = ps.SCREEN_SIZE
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = BG
    cv2.circle(img, obj_pos, radius, OBJ, -1)
    for edge in (0.66, 0.33):
        cv2.circle(img, obj_pos, int(radius * edge), BG, 3)
    cv2.putText(img, "LASER NOT DETECTED  SCORE 300", (w - 600, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, HUD, 2)
    cv2.putText(img, "+300", (700, 300), cv2.FONT_HERSHEY_SIMPLEX, 1.0, FX, 2)
    cv2.rectangle(img, (300, 20), (900, 28), HUD, -1)
    return img


def view(laser_screen, seed, power=0.6, ambient=12, cast=None, core=True, sigma=5.0):
    cam = ps.screen_to_camera(laser_screen) if laser_screen else None
    fr = ps.camera_view(screen(), laser_cam=cam, laser_power=power, seed=seed, ambient=ambient,
                        exposure=0.6, core=core, laser_sigma=sigma)
    if cast is not None:                     # camera white balance off: BGR gains
        fr = np.clip(fr.astype(np.float32) * np.float32(cast), 0, 255).astype(np.uint8)
    return fr


def make():
    det = WhiteSceneDetector(ps.CAMERA_SIZE)
    det.set_roi(ps.QUAD + np.float32([[-14, -14], [14, -14], [14, 14], [-14, 14]]))
    # like the game: the top HUD band (score, time bar, laser status text) is not searched
    w = ps.SCREEN_SIZE[0]
    det.set_exclusion([[ps.screen_to_camera(p) for p in ((0, 0), (w, 0), (w, 68), (0, 68))]])
    return det


CASES = {
    "normal": {},
    "weak laser": {"power": 0.3},
    "lit room": {"ambient": 45},
    "lime colour cast": {"cast": (0.7, 1.15, 1.25)},   # like the classroom camera (B, G, R gains)
    "no white core": {"core": False},
    # real dot: 2-3 camera px (classroom video, Dec 20 2026)
    "small dot": {"sigma": 1.2, "power": 0.5, "core": False},
    "small weak dot + lime cast": {"sigma": 1.2, "power": 0.35, "core": False, "cast": (0.7, 1.15, 1.25)},
}


class TestGreenBlue(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()

    def tearDown(self):
        self.clock.restore()

    def test_no_false_laser(self):
        for name, kw in CASES.items():
            kw = {k: v for k, v in kw.items() if k not in ("power", "core", "sigma")}
            det = make()
            found = [det.process(view(None, i, **kw)).laser for i in range(30)]
            self.assertTrue(all(f is None for f in found), (name, [f for f in found if f]))

    def test_laser_on_background(self):
        for name, kw in CASES.items():
            det = make()
            for i in range(20):
                r = det.process(view((900, 600), i, **kw))
            self.assertIsNotNone(r.laser, name)
            self.assertLess(dist(r.laser, ps.screen_to_camera((900, 600))), 3, name)
            self.assertFalse(r.on_object, name)

    def test_laser_on_target(self):
        for name, kw in CASES.items():
            for pos in ((500, 400), (528, 404)):
                det = make()
                for i in range(20):
                    r = det.process(view(pos, i, **kw))
                self.assertIsNotNone(r.laser, (name, pos))
                self.assertTrue(r.on_object, (name, pos))
                self.assertEqual(len(r.objects), 1, (name, pos))

    def test_target_found_without_laser(self):
        det = make()
        for i in range(10):
            r = det.process(view(None, i))
        self.assertEqual(len(r.objects), 1)
        self.assertLess(dist(r.objects[0].center, ps.screen_to_camera((500, 400))), 4)


if __name__ == "__main__":
    unittest.main()
