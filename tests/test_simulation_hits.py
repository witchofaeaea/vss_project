import unittest

from backend.models import LaserSample, Shot
from game.settings import HIT_SCORE
from game.simulation import GameSimulation, SceneHit, combo_multiplier, zone_for_ratio
from game.target_manager import TargetManager


def shot_at(t, screen_pos, shot_id=1):
    sample = LaserSample(t, 0.0, 0.0, screen_pos[0], screen_pos[1], True)
    return Shot(shot_id=shot_id, t_trigger=t, esp_millis=None, source="test", sample=sample, frame_age_ms=0.0)


def time_now():
    import time
    return time.monotonic()


class TestSimulationHits(unittest.TestCase):
    def setUp(self):
        self.manager = TargetManager(screen_size=(800, 600), start_target=True)
        self.sim = GameSimulation(self.manager, trigger_source="udp",
                                  trigger_options={"host": "127.0.0.1", "port": 5098}, log_sessions=False)
        self.target = self.manager.get_targets()[0]
        self.pos = self.target.get_position()

    def test_zones_and_combo(self):
        self.assertEqual(zone_for_ratio(0.1), 0)
        self.assertEqual(zone_for_ratio(0.5), 1)
        self.assertEqual(zone_for_ratio(1.05), 2)
        self.assertEqual([combo_multiplier(c) for c in (1, 3, 4, 7, 100)], [1, 1, 2, 3, 4])

    def test_camera_on_object_is_hit_with_zone(self):
        self.sim.add_laser(1.0, (0, 0), (0, 0), True, SceneHit(True, self.pos, 0.1))
        result = self.sim.evaluate_hit(shot_at(1.0, (0, 0)))   # homography far off: camera wins
        self.assertTrue(result.hit)
        self.assertEqual(result.score, HIT_SCORE * 3)
        self.assertIs(self.sim.take_hit(1).target, self.target)

    def test_camera_not_on_object_is_miss(self):
        self.sim.add_laser(2.0, (0, 0), self.pos, True, SceneHit(False))
        result = self.sim.evaluate_hit(shot_at(2.0, self.pos))   # homography says hit: camera wins
        self.assertFalse(result.hit)

    def test_object_far_from_any_target_is_miss(self):
        self.sim.add_laser(3.0, (0, 0), (5, 5), True, SceneHit(True, (5, 5), 0.1))
        self.assertFalse(self.sim.evaluate_hit(shot_at(3.0, (5, 5))).hit)

    def test_unreliable_mapping_takes_closest_target(self):
        self.sim.add_laser(6.0, (0, 0), (0, 0), True, SceneHit(True, (5, 5), 0.1, mapping_reliable=False))
        self.assertTrue(self.sim.evaluate_hit(shot_at(6.0, (5, 5))).hit)

    def test_keyboard_trigger_works_in_any_mode(self):
        self.sim.add_laser(time_now(), (0, 0), self.pos, True)
        self.sim.fire_keyboard()
        shots = self.sim.get_shots()
        self.assertEqual(len(shots), 1)
        self.assertLess(shots[0][0].shot_id, 0)

    def test_mouse_mode_uses_geometry(self):
        result = self.sim.evaluate_hit(shot_at(4.0, self.pos))
        self.assertTrue(result.hit)

    def test_miss_resets_combo(self):
        self.sim.combo = 5
        self.sim.evaluate_hit(shot_at(5.0, (1, 1)))
        self.assertEqual(self.sim.combo, 0)

    def test_start_target_waits_then_moves(self):
        self.manager.update(10.0)
        self.assertEqual(self.target.get_position(), self.pos)
        self.manager.start()
        self.manager.update(0.1)
        self.assertNotEqual(self.target.get_position(), self.pos)

    def test_expired_target_is_replaced(self):
        self.manager.start()
        self.sim.combo = 4
        self.assertEqual(self.sim.update_targets(100.0), 1)     # escaped
        self.assertEqual(self.sim.combo, 0)                      # escape breaks the combo
        self.assertEqual(self.manager.get_target_count(), 1)
        self.assertNotIn(self.target, self.manager.get_targets())


if __name__ == "__main__":
    unittest.main()
