
import unittest
from unittest.mock import patch

from game.target_manager import TargetManager
from game.settings import INITIAL_TARGET_COUNT, MAX_TARGET_COUNT


class TestTargetManager(unittest.TestCase):

    def setUp(self):
        self.manager = TargetManager(screen_size=(800, 600))

    def test_initial_target_count(self):
        self.assertEqual(
            self.manager.get_target_count(),
            INITIAL_TARGET_COUNT
        )

    def test_spawn_target(self):
        initial_count = self.manager.get_target_count()

        self.manager.spawn_target()

        self.assertEqual(
            self.manager.get_target_count(),
            initial_count + 1
        )

    def test_maximum_target_limit(self):
        for _ in range(MAX_TARGET_COUNT + 5):
            self.manager.spawn_target()

        self.assertEqual(
            self.manager.get_target_count(),
            MAX_TARGET_COUNT
        )

    def test_register_hit_increments_total_hits(self):
        self.manager.register_hit()

        self.assertEqual(self.manager.total_hits, 1)

    def test_spawn_target_after_three_hits(self):
        initial_count = self.manager.get_target_count()

        self.manager.register_hit()
        self.manager.register_hit()

        self.assertEqual(
            self.manager.get_target_count(),
            initial_count
        )

        self.manager.register_hit()

        self.assertEqual(
            self.manager.get_target_count(),
            initial_count + 1
        )

    def test_remove_target(self):
        target = self.manager.get_targets()[0]

        self.manager.remove_target(target)

        self.assertNotIn(target, self.manager.get_targets())

    def test_remove_nonexistent_target(self):
        target = object()
        initial_count = self.manager.get_target_count()

        self.manager.remove_target(target)

        self.assertEqual(
            self.manager.get_target_count(),
            initial_count
        )

    def test_get_target_positions(self):
        positions = self.manager.get_target_positions()

        self.assertEqual(
            len(positions),
            self.manager.get_target_count()
        )

    def test_inactive_targets_excluded_from_positions(self):
        target = self.manager.get_targets()[0]
        target.active = False

        positions = self.manager.get_target_positions()

        self.assertNotIn(target.target_id, positions)

    def test_update_targets(self):
        target = self.manager.get_targets()[0]

        with patch.object(target, "update") as update_mock:
            self.manager.update(0.1)

        update_mock.assert_called_once_with(0.1)

    def test_increase_all_speeds(self):
        targets = self.manager.get_targets()

        with patch.object(targets[0], "increase_speed") as speed_mock:
            self.manager.increase_all_speeds()

        speed_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
