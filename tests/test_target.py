
import unittest

from game.target import Target
from game.settings import TARGET_SIZE, TARGET_SPEED


class TestTarget(unittest.TestCase):

    def setUp(self):
        self.screen_size = (800, 600)
        self.target = Target("test_target", self.screen_size)

    def test_initial_position_inside_screen(self):
        self.assertGreaterEqual(self.target.x, self.target.radius)
        self.assertLessEqual(
            self.target.x,
            self.screen_size[0] - self.target.radius
        )
        self.assertGreaterEqual(self.target.y, self.target.radius)
        self.assertLessEqual(
            self.target.y,
            self.screen_size[1] - self.target.radius
        )

    def test_initial_values(self):
        self.assertEqual(self.target.target_id, "test_target")
        self.assertEqual(self.target.radius, TARGET_SIZE // 2)
        self.assertTrue(self.target.active)

    def test_get_position(self):
        self.target.x = 200
        self.target.y = 150

        self.assertEqual(self.target.get_position(), (200, 150))

    def test_target_moves(self):
        self.target.x = 400
        self.target.y = 300
        self.target.speed_x = 100
        self.target.speed_y = 50
        self.target.direction_change_timer = 5

        self.target.update(0.5)

        self.assertEqual(self.target.x, 450)
        self.assertEqual(self.target.y, 325)

    def test_right_boundary_bounce(self):
        self.target.x = 790
        self.target.y = 300
        self.target.speed_x = 100
        self.target.speed_y = 0
        self.target.direction_change_timer = 5

        self.target.update(0.1)

        self.assertEqual(
            self.target.x,
            self.screen_size[0] - self.target.radius
        )
        self.assertLess(self.target.speed_x, 0)

    def test_left_boundary_bounce(self):
        self.target.x = 10
        self.target.y = 300
        self.target.speed_x = -100
        self.target.speed_y = 0
        self.target.direction_change_timer = 5

        self.target.update(0.1)

        self.assertEqual(self.target.x, self.target.radius)
        self.assertGreater(self.target.speed_x, 0)

    def test_bottom_boundary_bounce(self):
        self.target.x = 400
        self.target.y = 590
        self.target.speed_x = 0
        self.target.speed_y = 100
        self.target.direction_change_timer = 5

        self.target.update(0.1)

        self.assertEqual(
            self.target.y,
            self.screen_size[1] - self.target.radius
        )
        self.assertLess(self.target.speed_y, 0)

    def test_top_boundary_bounce(self):
        self.target.x = 400
        self.target.y = 10
        self.target.speed_x = 0
        self.target.speed_y = -100
        self.target.direction_change_timer = 5

        self.target.update(0.1)

        self.assertEqual(self.target.y, self.target.radius)
        self.assertGreater(self.target.speed_y, 0)

    def test_increase_speed(self):
        self.target.speed_x = 100
        self.target.speed_y = 100

        self.target.increase_speed()

        self.assertAlmostEqual(self.target.speed_x, 110)
        self.assertAlmostEqual(self.target.speed_y, 110)

    def test_speed_limit(self):
        max_speed = TARGET_SPEED * 2

        self.target.speed_x = max_speed
        self.target.speed_y = -max_speed

        self.target.increase_speed()

        self.assertLessEqual(abs(self.target.speed_x), max_speed)
        self.assertLessEqual(abs(self.target.speed_y), max_speed)


if __name__ == "__main__":
    unittest.main()
