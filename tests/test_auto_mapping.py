import unittest

import cv2
import numpy as np

from game.auto_mapping import LATENCY_S, HomographyLearner
from tests import projection_sim as ps


def train(spread, n=80, seed=0):
    rng = np.random.default_rng(seed)
    H = ps.homography()
    learner = HomographyLearner(ps.SCREEN_SIZE)
    for k in range(n):
        sp = (rng.uniform(0.5 - spread / 2, 0.5 + spread / 2) * ps.SCREEN_SIZE[0],
              rng.uniform(0.5 - spread / 2, 0.5 + spread / 2) * ps.SCREEN_SIZE[1])
        cam = cv2.perspectiveTransform(np.float32([[sp]]), H)[0, 0] + rng.normal(0, 4, 2)
        learner.record_targets(float(k), [sp])
        learner.add_observation(k + LATENCY_S, [tuple(cam)])
    return learner


class TestHomographyLearner(unittest.TestCase):
    def test_learns_mapping_from_one_moving_target(self):
        learner = train(0.9)
        self.assertIsNotNone(learner.H)
        self.assertTrue(learner.roi_ready)
        cam = ps.screen_to_camera((400, 300))
        mapped = cv2.perspectiveTransform(np.float32([[cam]]), learner.H)[0, 0]
        self.assertLess(np.hypot(mapped[0] - 400, mapped[1] - 300), 10)

    def test_small_area_gives_mapping_but_no_projected_area(self):
        learner = train(0.45)
        self.assertIsNotNone(learner.H)
        self.assertFalse(learner.roi_ready)

    def test_count_mismatch_is_ignored(self):
        learner = HomographyLearner(ps.SCREEN_SIZE)
        learner.record_targets(0.0, [(100, 100)])
        learner.add_observation(LATENCY_S, [(1, 1), (2, 2)])
        self.assertEqual(len(learner.pairs), 0)


if __name__ == "__main__":
    unittest.main()
