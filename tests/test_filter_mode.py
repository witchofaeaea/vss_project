"""Red filter mode: hit test from screen coordinates, exposure tuning maths, red-dot calibration,
palette rule (R = 0)."""
import os
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import cv2
import numpy as np

from backend.models import LaserSample, Shot
from game import filter_setup
from game.screen_calibration import find_dot
from game.simulation import GameSimulation
from game.target_manager import TargetManager


def shot_at(t, screen_pos, shot_id=1):
    sample = LaserSample(t, 0.0, 0.0, screen_pos[0], screen_pos[1], True)
    return Shot(shot_id=shot_id, t_trigger=t, esp_millis=None, source="test", sample=sample, frame_age_ms=0.0)


class TestScreenCoordinateHits(unittest.TestCase):
    def make(self, **kw):
        manager = TargetManager(screen_size=(800, 600), start_target=True)
        sim = GameSimulation(manager, trigger_source="udp",
                             trigger_options={"host": "127.0.0.1", "port": 5097}, log_sessions=False, **kw)
        target = manager.get_targets()[0]
        return sim, target

    def test_tolerance_catches_a_slightly_off_laser(self):
        sim, target = self.make(camera_mode=True, hit_tolerance=12)
        x, y = target.get_position()
        self.assertTrue(sim.evaluate_hit(shot_at(1.0, (x + target.radius + 8, y))).hit)

    def test_far_laser_is_a_miss(self):
        sim, target = self.make(camera_mode=True, hit_tolerance=12)
        x, y = target.get_position()
        self.assertFalse(sim.evaluate_hit(shot_at(1.0, (x + target.radius + 40, y))).hit)

    def test_centre_is_the_best_zone(self):
        sim, target = self.make(camera_mode=True, hit_tolerance=12)
        x, y = target.get_position()
        sim.evaluate_hit(shot_at(1.0, (x + 1, y)))
        self.assertEqual(sim.take_hit(1).zone, 0)

    def test_camera_mode_uses_where_the_target_was_when_the_camera_saw_it(self):
        sim, target = self.make(camera_mode=True, hit_tolerance=0)
        old = target.get_position()
        T = 50.0
        sim.record_targets(T - 0.08)              # what the camera saw (projector + camera delay)
        target.x += 150
        sim.record_targets(T)
        self.assertTrue(sim.evaluate_hit(shot_at(T, old)).hit)

    def test_mouse_mode_still_uses_the_target_as_drawn_now(self):
        sim, target = self.make(camera_mode=False)
        old = target.get_position()
        T = 50.0
        sim.record_targets(T - 0.08)
        target.x += 150
        sim.record_targets(T)
        self.assertFalse(sim.evaluate_hit(shot_at(T, old)).hit)


class TestExposureTuning(unittest.TestCase):
    def test_dark_picture_raises_exposure(self):
        exp, gain = filter_setup.next_settings(6000, 1.0, 60.0, 15000)
        self.assertGreater(exp, 6000)
        self.assertEqual(gain, 1.0)

    def test_saturated_picture_lowers_exposure_a_lot(self):
        exp, _ = filter_setup.next_settings(6000, 1.0, 255.0, 15000)
        self.assertLess(exp, 2500)

    def test_gain_is_used_only_above_the_max_exposure(self):
        exp, gain = filter_setup.next_settings(14000, 1.0, 20.0, 15000)
        self.assertEqual(exp, 15000)
        self.assertGreater(gain, 1.0)
        self.assertLessEqual(gain, filter_setup.MAX_GAIN)

    def test_gain_falls_back_to_one_when_exposure_is_enough(self):
        exp, gain = filter_setup.next_settings(15000, 4.0, 255.0, 15000)      # saturated at gain 4
        self.assertLess(gain, 4.0)
        exp, gain = filter_setup.next_settings(10000, 2.0, 200.0, 15000)      # slightly too bright
        self.assertEqual(gain, 1.0)
        self.assertLess(exp, 15000)

    def test_converges_on_a_linear_camera(self):
        """Fake camera: level = k * exposure * gain. The loop must end inside the tolerance."""
        k = 0.01
        exp, gain = 6000.0, 1.0
        for _ in range(5):
            level = min(255.0, k * exp * gain)
            if filter_setup.LEVEL_TOLERANCE[0] <= level <= filter_setup.LEVEL_TOLERANCE[1]:
                break
            exp, gain = filter_setup.next_settings(exp, gain, level, 15000)
        self.assertTrue(filter_setup.LEVEL_TOLERANCE[0] <= min(255.0, k * exp * gain) <= filter_setup.LEVEL_TOLERANCE[1])

    def test_red_level_ignores_the_dark_room_around_the_screen(self):
        img = np.zeros((720, 1280, 3), np.int16)
        img[100:600, 200:1100, 2] = 130                        # projected area = 40 % of the picture
        self.assertAlmostEqual(filter_setup.red_level([img]), 130.0, delta=2)


class TestRedDotCalibration(unittest.TestCase):
    def frames(self, laser=None):
        base = np.full((720, 1280, 3), 6, np.int16)
        img = base.copy()
        cv2.circle(img, (400, 300), 20, (0, 0, 160), -1)        # red calibration dot (BGR)
        if laser is not None:
            cv2.circle(img, laser, 3, (255, 255, 255), -1)       # tiny bright laser spot
        return base, [img, img.copy()]

    def test_finds_the_red_dot(self):
        base, frames = self.frames()
        x, y = find_dot(base, frames, min_rise=30, channel=2, blur=5.0)
        self.assertAlmostEqual(x, 400, delta=1.5)
        self.assertAlmostEqual(y, 300, delta=1.5)

    def test_a_laser_spot_does_not_pull_the_dot_position(self):
        base, frames = self.frames(laser=(900, 500))
        x, y = find_dot(base, frames, min_rise=30, channel=2, blur=5.0)
        self.assertAlmostEqual(x, 400, delta=1.5)
        self.assertAlmostEqual(y, 300, delta=1.5)

    def test_blue_dot_is_invisible_in_the_red_channel(self):
        base = np.full((720, 1280, 3), 6, np.int16)
        img = base.copy()
        cv2.circle(img, (400, 300), 20, (200, 60, 0), -1)        # blue-green dot
        self.assertIsNone(find_dot(base, [img, img], min_rise=30, channel=2, blur=5.0))


class TestPalette(unittest.TestCase):
    def test_filter_palette_has_no_red(self):
        import game.settings as st
        if st.CAMERA_FILTER != "red":
            self.skipTest("filter mode is off")
        for name in ("PALETTE_BACKGROUND", "PALETTE_OBJECT", "HUD_COLOR", "HUD_DIM", "LASER_OK_COLOR",
                     "MISS_COLOR", "EFFECT_TEXT_COLOR"):
            self.assertEqual(getattr(st, name)[0], 0, name)


if __name__ == "__main__":
    unittest.main()


class TestHitLookback(unittest.TestCase):
    """Big targets (Dec 21, 2026): the laser was on the target a few frames before the trigger,
    the hand moved while pulling it -> still a hit; never on the target -> still a miss."""

    def make(self):
        manager = TargetManager(screen_size=(800, 600), start_target=True)
        sim = GameSimulation(manager, trigger_source="udp",
                             trigger_options={"host": "127.0.0.1", "port": 5098}, log_sessions=False,
                             camera_mode=True, hit_tolerance=20)
        return sim, manager.get_targets()[0]

    def feed(self, sim, t, pos):
        sim._matcher.add_sample(LaserSample(t, 0.0, 0.0, pos[0], pos[1], True))

    def test_on_target_just_before_trigger_is_a_hit(self):
        sim, target = self.make()
        x, y = target.get_position()
        self.feed(sim, 9.85, (x, y))                          # on the target
        self.feed(sim, 9.95, (x + target.radius + 60, y))     # jerked off while pulling
        shot = shot_at(10.0, (x + target.radius + 60, y))
        self.assertTrue(sim.evaluate_hit(shot).hit)

    def test_laser_not_seen_at_trigger_but_just_before(self):
        sim, target = self.make()
        x, y = target.get_position()
        self.feed(sim, 9.8, (x + 5, y))
        shot = Shot(shot_id=2, t_trigger=10.0, esp_millis=None, source="test", sample=None, frame_age_ms=None)
        self.assertTrue(sim.evaluate_hit(shot).hit)

    def test_never_on_target_is_a_miss(self):
        sim, target = self.make()
        x, y = target.get_position()
        for i in range(5):
            self.feed(sim, 9.7 + 0.06 * i, (x + target.radius + 80, y))
        self.assertFalse(sim.evaluate_hit(shot_at(10.0, (x + target.radius + 80, y))).hit)

    def test_on_target_long_before_is_a_miss(self):
        sim, target = self.make()
        x, y = target.get_position()
        self.feed(sim, 9.0, (x, y))                           # 1 s before: too old
        self.assertFalse(sim.evaluate_hit(shot_at(10.0, (x + target.radius + 80, y))).hit)
