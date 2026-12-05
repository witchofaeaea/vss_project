import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from backend.session_reader import archive_sessions, load_sessions, player_rounds
from game.leaderboard_view import round_rows


def write_session(folder, name, player, score, started):
    """Writes a minimal summary + csv pair, like SessionLogger does."""
    (Path(folder) / f"{name}_summary.json").write_text(json.dumps({
        "player": player, "started_at": started, "shots": 1, "hits": 1, "misses": 0,
        "no_position": 0, "accuracy": 1.0, "total_score": score,
    }), encoding="utf-8")
    (Path(folder) / f"{name}.csv").write_text("shot_id\n1\n", encoding="utf-8")


class TestPlayerRounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        write_session(self.dir, "s3", "Ali", 30, "2026-01-03T10:00:00")
        write_session(self.dir, "s1", "Ali", 10, "2026-01-01T10:00:00")
        write_session(self.dir, "s2", "Ayse", 99, "2026-01-02T10:00:00")
        write_session(self.dir, "s4", " ali ", 20, "2026-01-04T10:00:00")

    def tearDown(self):
        self.tmp.cleanup()

    def test_rounds_oldest_first_and_case_insensitive(self):
        rounds = player_rounds(load_sessions(self.dir), "Ali")
        self.assertEqual([r.total_score for r in rounds], [10, 30, 20])

    def test_unknown_player_gives_empty(self):
        self.assertEqual(player_rounds(load_sessions(self.dir), "Nobody"), [])

    def test_round_rows_numbering(self):
        rounds = player_rounds(load_sessions(self.dir), "Ali")
        rows = round_rows(rounds, current_name="s4")
        self.assertEqual([r["player"] for r in rows], ["Round 1", "Round 2", "Round 3"])
        self.assertEqual([r["current"] for r in rows], [False, False, True])


class TestArchiveSessions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        write_session(self.dir, "session_a", "Ali", 10, "2026-01-01T10:00:00")
        write_session(self.dir, "session_b", "Ayse", 20, "2026-01-02T10:00:00")

    def tearDown(self):
        self.tmp.cleanup()

    def test_moves_files_and_keeps_them(self):
        target = archive_sessions(self.dir, archive_name="test_reset")
        self.assertEqual(target, Path(self.dir) / "archive" / "test_reset")
        self.assertEqual(sorted(p.name for p in target.iterdir()),
                         ["session_a.csv", "session_a_summary.json", "session_b.csv", "session_b_summary.json"])
        self.assertEqual(load_sessions(self.dir), [])  # live list is now empty

    def test_nothing_to_archive(self):
        archive_sessions(self.dir, archive_name="first")
        self.assertIsNone(archive_sessions(self.dir, archive_name="second"))


if __name__ == "__main__":
    unittest.main()
