import unittest
from datetime import datetime
from pathlib import Path

from backend.session_reader import SessionRecord
from game.leaderboard_view import leaderboard_rows


def rec(name, player, score, accuracy):
    return SessionRecord(
        name=name, player=player, started_at=datetime(2026, 1, 1, 10, 0),
        shots=10, hits=0, misses=0, no_position=0, accuracy=accuracy,
        total_score=score, summary_path=Path(name + "_summary.json"), csv_path=Path(name + ".csv"),
    )


class TestLeaderboardRows(unittest.TestCase):
    def test_ranks_and_marks_current_session(self):
        records = [rec("s1", "Ali", 50, 0.5), rec("s2", "Ayse", 80, 0.8), rec("s3", "Mehmet", 20, None)]
        rows = leaderboard_rows(records, current_name="s1")
        self.assertEqual([r["player"] for r in rows], ["Ayse", "Ali", "Mehmet"])
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3])
        self.assertEqual([r["current"] for r in rows], [False, True, False])
        self.assertEqual(rows[0]["accuracy"], "80%")
        self.assertEqual(rows[2]["accuracy"], "-")

    def test_limit_keeps_top_only(self):
        records = [rec(f"s{i}", f"P{i}", i, 0.1) for i in range(8)]
        rows = leaderboard_rows(records, limit=5)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["score"], 7)

    def test_empty_records(self):
        self.assertEqual(leaderboard_rows([]), [])


if __name__ == "__main__":
    unittest.main()
