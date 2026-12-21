import unittest

import cv2
import numpy as np

from game.screen_calibration import dot_positions, find_dot
from tests import projection_sim as ps

BG = (0, 100, 45)
OBJ = (0, 215, 255)


class TestScreenCalibration(unittest.TestCase):
    def test_dots_give_accurate_homography(self):
        base = ps.camera_view(ps.flat(BG), seed=1).astype(np.int16)
        cam, scr = [], []
        for pos in dot_positions(ps.SCREEN_SIZE):
            img = ps.flat(BG)
            cv2.circle(img, (int(pos[0]), int(pos[1])), 30, OBJ, -1)
            # a laser elsewhere must not move the result
            frame = ps.camera_view(img, seed=2, laser_cam=(640, 360)).astype(np.int16)
            found = find_dot(base, [frame])
            self.assertIsNotNone(found)
            cam.append(found)
            scr.append(pos)
        H, _ = cv2.findHomography(np.float32(cam), np.float32(scr))
        test = ps.screen_to_camera((300, 700))
        mapped = cv2.perspectiveTransform(np.float32([[test]]), H)[0, 0]
        self.assertLess(np.hypot(mapped[0] - 300, mapped[1] - 700), 5)

    def test_no_dot_returns_none(self):
        base = ps.camera_view(ps.flat(BG), seed=1).astype(np.int16)
        self.assertIsNone(find_dot(base, [ps.camera_view(ps.flat(BG), seed=3).astype(np.int16)]))


if __name__ == "__main__":
    unittest.main()
