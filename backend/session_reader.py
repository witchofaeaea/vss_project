"""Reads finished sessions from the log folder and builds the score table.

Reads only what SessionLogger writes:
    session_<date>_<time>_summary.json  one record per session (score, accuracy, player)
    session_<date>_<time>.csv           one row per shot (used for the hit map)

Nothing here writes files. Broken or half-written files are skipped, so one bad
session never hides the others.
"""
import csv
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

ANONYMOUS = "(anonymous)"


@dataclass
class SessionRecord:
    name: str                 # file name without _summary.json, e.g. "session_20260104_101500"
    player: str
    started_at: Optional[datetime]
    shots: int
    hits: int
    misses: int
    no_position: int
    accuracy: Optional[float]  # 0..1, None if nothing was evaluated
    total_score: int
    summary_path: Path
    csv_path: Path


@dataclass
class ShotPoint:
    shot_id: int
    scr_x: Optional[float]
    scr_y: Optional[float]
    hit: Optional[bool]
    score: Optional[int]
    target_id: str


def _parse_time(text) -> Optional[datetime]:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _to_int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_bool(value) -> Optional[bool]:
    if value in (None, ""):
        return None
    return str(value).strip().lower() == "true"


def load_session(summary_path) -> Optional[SessionRecord]:
    """Loads one session. Returns None if the summary file is missing or broken."""
    summary_path = Path(summary_path)
    try:
        data = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    name = summary_path.name[: -len("_summary.json")] if summary_path.name.endswith("_summary.json") else summary_path.stem
    return SessionRecord(
        name=name,
        player=str(data.get("player") or ANONYMOUS),
        started_at=_parse_time(data.get("started_at")),
        shots=_to_int(data.get("shots")),
        hits=_to_int(data.get("hits")),
        misses=_to_int(data.get("misses")),
        no_position=_to_int(data.get("no_position")),
        accuracy=_to_float(data.get("accuracy")),
        total_score=_to_int(data.get("total_score")),
        summary_path=summary_path,
        csv_path=summary_path.with_name(f"{name}.csv"),
    )


def load_sessions(log_dir="sessions") -> List[SessionRecord]:
    """All readable sessions in the folder, newest first."""
    folder = Path(log_dir)
    if not folder.is_dir():
        return []
    records = [r for r in (load_session(p) for p in folder.glob("*_summary.json")) if r is not None]
    # Sessions without a start time go last.
    records.sort(key=lambda r: (r.started_at is not None, r.started_at or datetime.min), reverse=True)
    return records


def leaderboard(sessions: List[SessionRecord], limit: int = 10) -> List[SessionRecord]:
    """Ranks sessions by total score. Ties: higher accuracy first, then earlier session first."""
    def key(r: SessionRecord):
        return (-r.total_score, -(r.accuracy or 0.0), r.started_at or datetime.max)

    return sorted(sessions, key=key)[:limit]


def load_shots(csv_path) -> List[ShotPoint]:
    """Reads the per-shot rows of one session. Missing file gives an empty list."""
    path = Path(csv_path)
    if not path.is_file():
        return []
    points = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            points.append(ShotPoint(
                shot_id=_to_int(row.get("shot_id"), default=-1),
                scr_x=_to_float(row.get("scr_x")),
                scr_y=_to_float(row.get("scr_y")),
                hit=_to_bool(row.get("hit")),
                score=None if row.get("score") in (None, "") else _to_int(row.get("score")),
                target_id=row.get("target_id") or "",
            ))
    return points


def hit_map(csv_path) -> List[Tuple[float, float, bool]]:
    """(x, y, hit) for every shot that has a screen position and was judged by the game."""
    return [(p.scr_x, p.scr_y, p.hit) for p in load_shots(csv_path)
            if p.scr_x is not None and p.scr_y is not None and p.hit is not None]


def player_rounds(records: List[SessionRecord], player: str) -> List[SessionRecord]:
    """All sessions of one player, oldest first. Round number = position + 1.
    Names are compared ignoring case and surrounding spaces."""
    wanted = player.strip().lower()
    mine = [r for r in records if r.player.strip().lower() == wanted]
    return sorted(mine, key=lambda r: (r.started_at is None, r.started_at or datetime.min))


def archive_sessions(log_dir="sessions", archive_name: Optional[str] = None) -> Optional[Path]:
    """Moves all session files into a new folder under log_dir/archive. Nothing is deleted.
    Returns the archive folder, or None if there was nothing to move."""
    import shutil
    from datetime import datetime as _dt

    folder = Path(log_dir)
    files = [p for p in folder.glob("session_*") if p.is_file()]
    if not files:
        return None
    target = folder / "archive" / (archive_name or _dt.now().strftime("reset_%Y%m%d_%H%M%S"))
    target.mkdir(parents=True, exist_ok=True)
    for p in files:
        shutil.move(str(p), str(target / p.name))
    return target


def _started_key(r: SessionRecord):
    return (r.started_at is None, r.started_at or datetime.min)


def _is_named(r: SessionRecord) -> bool:
    name = r.player.strip()
    return bool(name) and name != ANONYMOUS


def known_player_names(records: List[SessionRecord]) -> List[str]:
    """Named players, most recently played first. Anonymous sessions are left out."""
    last_played = {}
    for r in sorted(records, key=_started_key):
        if _is_named(r):
            last_played[r.player.strip()] = r.started_at or datetime.min  # later sessions overwrite
    return sorted(last_played, key=lambda n: last_played[n], reverse=True)


def score_matrix(records: List[SessionRecord], max_rounds: int = 8) -> dict:
    """Player x round table.

    Rounds are counted per player: each player's first game is Round 1, second is Round 2.
    cells[(player, N)] is the score of that player's N-th game. totals[player] counts all
    games, even hidden ones. round_numbers keeps only the last max_rounds columns.
    """
    played = {}
    cells = {}
    totals = {}
    for r in sorted(records, key=_started_key):
        if not _is_named(r):
            continue
        name = r.player.strip()
        played[name] = played.get(name, 0) + 1
        cells[(name, played[name])] = r.total_score
        totals[name] = totals.get(name, 0) + r.total_score

    most_rounds = max(played.values(), default=0)
    numbers = list(range(1, most_rounds + 1))
    players = sorted(totals, key=lambda n: (-totals[n], n.lower()))
    return {
        "round_numbers": numbers[-max_rounds:],
        "players": players,
        "cells": cells,
        "totals": totals,
    }
