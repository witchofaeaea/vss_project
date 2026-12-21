"""Scene detector on a simulated projector -> camera image (colour shift, vignetting, perspective)."""
import unittest

import cv2
import numpy as np

from tests import projection_sim as ps
from vision.scene_detector import CalibrationError, SceneDetector, build_color_model

BG = (0, 10, 26)
OBJ = (0, 215, 255)
CENTER = (768, 432)
RADIUS = 70


def target_screen():
    img = ps.flat(BG)
    cv2.circle(img, CENTER, RADIUS, OBJ, -1)
    return img


class TestSceneDetector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bg = [ps.camera_view(ps.flat(BG), seed=i) for i in range(4)]
        # a laser left on during calibration must not end up in the references
        obj = [ps.camera_view(ps.flat(OBJ), seed=10 + i, laser_cam=(600, 400)) for i in range(4)]
        cls.model = build_color_model(bg, obj)

    def detect(self, screen_point, power=0.6):
        det = SceneDetector(self.model)
        cam = ps.screen_to_camera(screen_point) if screen_point else None
        frame = ps.camera_view(target_screen(), laser_cam=cam, laser_power=power, seed=3)
        return det.process(frame), cam

    def test_projected_area_and_corners_found(self):
        self.assertIsNotNone(self.model.quad)
        np.testing.assert_allclose(self.model.quad, ps.QUAD, atol=8)

    def test_laser_on_background(self):
        result, cam = self.detect((300, 650))
        self.assertIsNotNone(result.laser)
        self.assertLess(np.hypot(result.laser[0] - cam[0], result.laser[1] - cam[1]), 3)
        self.assertFalse(result.on_object)

    def test_laser_on_object_centre(self):
        result, _ = self.detect(CENTER)
        self.assertIsNotNone(result.laser)
        self.assertTrue(result.on_object)
        self.assertLess(result.laser_ratio, 0.2)

    def test_laser_near_object_edge(self):
        result, _ = self.detect((CENTER[0] + RADIUS - 8, CENTER[1]))
        self.assertTrue(result.on_object)
        self.assertGreater(result.laser_ratio, 0.66)

    def test_object_found_without_laser(self):
        result, _ = self.detect(None)
        self.assertIsNone(result.laser)
        self.assertEqual(len(result.objects), 1)

    def test_red_outside_projection_ignored(self):
        # the simulated room has a red poster outside the projected area
        result, _ = self.detect(None)
        self.assertFalse(result.laser_mask.any())

    def test_no_projection_change_raises(self):
        frames = [ps.camera_view(ps.flat(BG), seed=i) for i in range(3)]
        with self.assertRaises(CalibrationError):
            build_color_model(frames, frames)


if __name__ == "__main__":
    unittest.main()
