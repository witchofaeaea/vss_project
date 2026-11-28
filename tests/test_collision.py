
import unittest
from types import SimpleNamespace

from game.collision import check_collision, find_hit_target


class TestCollision(unittest.TestCase):

    def setUp(self):
        self.target = SimpleNamespace(
            active=True,
            radius=35,
            get_position=lambda: (100, 100)
        )

    def test_hit_inside_target(self):
        self.assertTrue(check_collision((110, 110), self.target))

    def test_hit_on_target_boundary(self):
        self.assertTrue(check_collision((135, 100), self.target))

    def test_miss_outside_target(self):
        self.assertFalse(check_collision((140, 100), self.target))

    def test_none_shot_position(self):
        self.assertFalse(check_collision(None, self.target))

    def test_inactive_target(self):
        self.target.active = False
        self.assertFalse(check_collision((100, 100), self.target))

    def test_find_hit_target(self):
        targets = [
            SimpleNamespace(
                active=True,
                radius=20,
                get_position=lambda: (300, 300)
            ),
            self.target
        ]

        result = find_hit_target((100, 100), targets)

        self.assertIs(result, self.target)

    def test_find_hit_target_returns_none(self):
        result = find_hit_target((500, 500), [self.target])
        self.assertIsNone(result)

    def test_find_hit_target_with_none_position(self):
        result = find_hit_target(None, [self.target])
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
