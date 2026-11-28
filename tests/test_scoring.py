
import unittest
from unittest.mock import patch

from game.scoring import Scoring
from game.settings import HIT_SCORE, MISS_SCORE


class TestScoring(unittest.TestCase):

    def setUp(self):
        self.scoring = Scoring()

    def test_initial_values(self):
        self.assertEqual(self.scoring.score, 0)
        self.assertEqual(self.scoring.hits, 0)
        self.assertEqual(self.scoring.misses, 0)
        self.assertEqual(self.scoring.reaction_times, [])

    def test_register_hit(self):
        target = type("Target", (), {"spawn_time": 10.0})()

        with patch("game.scoring.time.perf_counter", return_value=12.0):
            reaction_time = self.scoring.register_hit(target)

        self.assertEqual(self.scoring.hits, 1)
        self.assertEqual(self.scoring.score, HIT_SCORE)
        self.assertEqual(reaction_time, 2000.0)
        self.assertEqual(self.scoring.reaction_times, [2000.0])

    def test_register_miss(self):
        self.scoring.register_miss()

        self.assertEqual(self.scoring.misses, 1)
        self.assertEqual(self.scoring.score, MISS_SCORE)

    def test_accuracy_without_shots(self):
        self.assertEqual(self.scoring.get_accuracy(), 0.0)

    def test_accuracy_with_hits_and_misses(self):
        self.scoring.hits = 3
        self.scoring.misses = 1

        self.assertEqual(self.scoring.get_accuracy(), 75.0)

    def test_average_reaction_time_without_hits(self):
        self.assertEqual(self.scoring.get_average_reaction_time(), 0.0)

    def test_average_reaction_time(self):
        self.scoring.reaction_times = [1000.0, 2000.0, 3000.0]

        self.assertEqual(self.scoring.get_average_reaction_time(), 2000.0)

    def test_summary(self):
        self.scoring.hits = 3
        self.scoring.misses = 1
        self.scoring.score = 300
        self.scoring.reaction_times = [1000.0, 2000.0]

        summary = self.scoring.get_summary()

        self.assertEqual(summary["score"], 300)
        self.assertEqual(summary["hits"], 3)
        self.assertEqual(summary["misses"], 1)
        self.assertEqual(summary["accuracy"], 75.0)
        self.assertEqual(summary["average_reaction_time_ms"], 1500.0)


if __name__ == "__main__":
    unittest.main()
