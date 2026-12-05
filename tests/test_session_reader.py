import json
import tempfile
import unittest
from pathlib import Path

from backend import HitResult, SessionLogger, ShotMatcher
from backend.session_reader import hit_map, leaderboard, load_session, load_sessions, load_shots
from backend.models import LaserSample
from network.trigger_source import TriggerEvent


def make_session(folder, name, player, hits_scores, misses=0):
    """Writes a real session with SessionLogger, so the test uses the real file format."""
    logger = SessionLogger(folder, player=player, session_name=name)
    matcher = ShotMatcher()
    matcher.add_sample(LaserSample(1.0, 1, 2, 300, 400))
    shot_id = 0
    for score in hits_scores:
        shot_id += 1
        shot = matcher.match(TriggerEvent(t_recv=1.01, shot_id=shot_id, esp_millis=None, source="test"))
        logger.log_shot(shot, HitResult(score > 0, score, "t1" if score else None))
    for _ in range(misses):
        shot_id += 1
        shot = matcher.match(TriggerEvent(t_recv=1.01, shot_id=shot_id, esp_millis=None, source="test"))
        logger.log_shot(shot, HitResult(False, 0, None))
    logger.close()


class TestSessionReader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_loads_summary_fields(self):
        make_session(self.dir, "session_a", "Ali", [10, 0, 5])
        rec = load_session(Path(self.dir) / "session_a_summary.json")
        self.assertEqual(rec.name, "session_a")
        self.assertEqual(rec.player, "Ali")
        self.assertEqual(rec.shots, 3)
        self.assertEqual(rec.hits, 2)
        self.assertEqual(rec.misses, 1)
        self.assertEqual(rec.total_score, 15)
        self.assertAlmostEqual(rec.accuracy, 0.667, places=3)
        self.assertEqual(rec.csv_path, Path(self.dir) / "session_a.csv")
        self.assertIsNotNone(rec.started_at)

    def test_empty_player_becomes_anonymous(self):
        make_session(self.dir, "session_b", "", [1])
        self.assertEqual(load_session(Path(self.dir) / "session_b_summary.json").player, "(anonymous)")

    def test_broken_summary_is_skipped(self):
        make_session(self.dir, "session_ok", "Ali", [5])
        (Path(self.dir) / "session_bad_summary.json").write_text("{not json", encoding="utf-8")
        (Path(self.dir) / "session_list_summary.json").write_text("[1, 2]", encoding="utf-8")
        names = [r.name for r in load_sessions(self.dir)]
        self.assertEqual(names, ["session_ok"])

    def test_missing_folder_gives_empty_list(self):
        self.assertEqual(load_sessions(Path(self.dir) / "nope"), [])

    def test_leaderboard_orders_by_score_then_accuracy(self):
        make_session(self.dir, "session_1", "Ali", [10, 10])        # 20 points, 2/2
        make_session(self.dir, "session_2", "Ayse", [10, 0, 0, 10]) # 20 points, 2/4
        make_session(self.dir, "session_3", "Mehmet", [5])          # 5 points
        board = leaderboard(load_sessions(self.dir))
        self.assertEqual([r.player for r in board], ["Ali", "Ayse", "Mehmet"])

    def test_leaderboard_limit(self):
        for i in range(4):
            make_session(self.dir, f"session_{i}", f"P{i}", [i + 1])
        self.assertEqual(len(leaderboard(load_sessions(self.dir), limit=2)), 2)

    def test_sessions_newest_first(self):
        make_session(self.dir, "session_old", "Old", [1])
        make_session(self.dir, "session_new", "New", [1])
        # Both sessions may start within the same second, so set the times explicitly.
        for name, started in (("session_old", "2025-01-01T10:00:00"), ("session_new", "2026-01-01T10:00:00")):
            path = Path(self.dir) / f"{name}_summary.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["started_at"] = started
            path.write_text(json.dumps(data), encoding="utf-8")
        names = [r.player for r in load_sessions(self.dir)]
        self.assertEqual(names, ["New", "Old"])

    def test_accuracy_none_when_nothing_evaluated(self):
        logger = SessionLogger(self.dir, player="X", session_name="session_none")
        logger.close()
        rec = load_session(Path(self.dir) / "session_none_summary.json")
        self.assertIsNone(rec.accuracy)
        self.assertEqual(rec.total_score, 0)

    def test_load_shots_parses_types(self):
        make_session(self.dir, "session_s", "Ali", [7, 0])
        shots = load_shots(Path(self.dir) / "session_s.csv")
        self.assertEqual(len(shots), 2)
        self.assertEqual(shots[0].score, 7)
        self.assertIs(shots[0].hit, True)
        self.assertIs(shots[1].hit, False)
        self.assertEqual(shots[0].scr_x, 300.0)
        self.assertEqual(shots[0].target_id, "t1")
        self.assertEqual(shots[1].target_id, "")

    def test_hit_map_skips_shots_without_position(self):
        logger = SessionLogger(self.dir, player="Ali", session_name="session_m")
        matcher = ShotMatcher()  # no laser sample -> no position
        shot = matcher.match(TriggerEvent(t_recv=1.0, shot_id=1, esp_millis=None, source="test"))
        logger.log_shot(shot, HitResult(False, 0, None))
        matcher.add_sample(LaserSample(2.0, 1, 2, 50.0, 60.0))
        shot = matcher.match(TriggerEvent(t_recv=2.01, shot_id=2, esp_millis=None, source="test"))
        logger.log_shot(shot, HitResult(True, 5, "t1"))
        logger.close()
        self.assertEqual(hit_map(Path(self.dir) / "session_m.csv"), [(50.0, 60.0, True)])

    def test_missing_csv_gives_empty(self):
        self.assertEqual(load_shots(Path(self.dir) / "none.csv"), [])


if __name__ == "__main__":
    unittest.main()
