import json
import tempfile
import unittest
from pathlib import Path

from backend.session_reader import known_player_names, load_sessions, score_matrix


def write_session(folder, name, player, score, started):
    (Path(folder) / f"{name}_summary.json").write_text(json.dumps({
        "player": player, "started_at": started, "shots": 1, "hits": 1, "misses": 0,
        "no_position": 0, "accuracy": 1.0, "total_score": score,
    }), encoding="utf-8")


class TestScoreMatrix(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        # Round order by start time: Ali 10, Ayse 20, Ali 30, Ayse 5, Anonymous 99 (not counted)
        write_session(d, "s1", "Ali", 10, "2026-01-01T10:00:00")
        write_session(d, "s2", "Ayse", 20, "2026-01-02T10:00:00")
        write_session(d, "s3", "Ali", 30, "2026-01-03T10:00:00")
        write_session(d, "s4", "Ayse", 5, "2026-01-04T10:00:00")
        write_session(d, "s5", "", 99, "2026-01-05T10:00:00")
        self.records = load_sessions(d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cells_totals_and_order(self):
        m = score_matrix(self.records)
        # Rounds are per player: Ali's 1st game is Round 1, 2nd is Round 2.
        self.assertEqual(m["round_numbers"], [1, 2])
        self.assertEqual(m["cells"][("Ali", 1)], 10)
        self.assertEqual(m["cells"][("Ali", 2)], 30)
        self.assertEqual(m["cells"][("Ayse", 1)], 20)
        self.assertEqual(m["cells"][("Ayse", 2)], 5)
        self.assertEqual(m["totals"], {"Ali": 40, "Ayse": 25})
        self.assertEqual(m["players"], ["Ali", "Ayse"])   # highest total first

    def test_only_last_rounds_are_shown_but_totals_keep_all(self):
        m = score_matrix(self.records, max_rounds=1)
        self.assertEqual(m["round_numbers"], [2])
        self.assertEqual(m["totals"]["Ali"], 40)

    def test_new_player_starts_at_round_one(self):
        write_session(self.tmp.name, "s6", "Zeynep", 7, "2026-01-06T10:00:00")
        m = score_matrix(load_sessions(self.tmp.name))
        self.assertEqual(m["cells"][("Zeynep", 1)], 7)
        self.assertEqual(m["round_numbers"], [1, 2])

    def test_known_names_most_recent_first_without_anonymous(self):
        self.assertEqual(known_player_names(self.records), ["Ayse", "Ali"])

    def test_empty(self):
        self.assertEqual(score_matrix([]), {"round_numbers": [], "players": [], "cells": {}, "totals": {}})
        self.assertEqual(known_player_names([]), [])


if __name__ == "__main__":
    unittest.main()


class TestMatrixTable(unittest.TestCase):
    def test_header_and_rows(self):
        from game.leaderboard_view import matrix_table
        m = {"round_numbers": [1, 2], "players": ["Ali", "Ayse"],
             "cells": {("Ali", 1): 10, ("Ayse", 2): 7}, "totals": {"Ali": 10, "Ayse": 7}}
        header, rows = matrix_table(m)
        self.assertEqual(header, ["Player", "R1", "R2", "Total"])
        self.assertEqual(rows, [["Ali", "10", "", "10"], ["Ayse", "", "7", "7"]])
