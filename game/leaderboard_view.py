"""Top-scores table for the game over screen.

Data comes from backend.session_reader (one record per finished session).
leaderboard_rows() is plain Python so it can be tested without a window;
draw_leaderboard() is the only part that needs pygame.
"""
from typing import List, Optional

from backend.session_reader import SessionRecord, leaderboard

WHITE = (255, 255, 255)
GREY = (160, 160, 160)
GOLD = (255, 200, 60)


def leaderboard_rows(records: List[SessionRecord], current_name: Optional[str] = None, limit: int = 5) -> List[dict]:
    """Top `limit` sessions as display rows. The row of the session that was just played is marked."""
    rows = []
    for rank, rec in enumerate(leaderboard(records, limit=limit), start=1):
        accuracy = "-" if rec.accuracy is None else f"{round(rec.accuracy * 100)}%"
        rows.append({
            "rank": rank,
            "player": rec.player,
            "score": rec.total_score,
            "accuracy": accuracy,
            "current": rec.name == current_name,
        })
    return rows


def draw_leaderboard(screen, font, x: int, y: int, rows: List[dict], line_height: int = 32) -> None:
    """Draws the table: header row, then one line per session. Current session is highlighted."""
    header = f"{'#':<3}{'Player':<16}{'Score':>7}{'Acc.':>7}"
    screen.blit(font.render(header, True, GREY), (x, y))
    for i, row in enumerate(rows, start=1):
        color = GOLD if row["current"] else WHITE
        line = f"{row['rank']:<3}{row['player'][:15]:<16}{row['score']:>7}{row['accuracy']:>7}"
        screen.blit(font.render(line, True, color), (x, y + i * line_height))


def round_rows(rounds: List[SessionRecord], current_name: Optional[str] = None) -> List[dict]:
    """One row per round of the same player, oldest first. Used when a player plays again."""
    rows = []
    for number, rec in enumerate(rounds, start=1):
        accuracy = "-" if rec.accuracy is None else f"{round(rec.accuracy * 100)}%"
        rows.append({
            "rank": number,
            "player": f"Round {number}",
            "score": rec.total_score,
            "accuracy": accuracy,
            "current": rec.name == current_name,
        })
    return rows
