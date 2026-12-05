"""Top-scores table for the game over screen.

Data comes from backend.session_reader (one record per finished session).
leaderboard_rows() is plain Python so it can be tested without a window;
draw_leaderboard() is the only part that needs pygame.
"""
from typing import List, Optional

import pygame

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


def matrix_table(matrix: dict):
    """Header and rows as plain text: Player | R<n> ... | Total. Pure logic, testable."""
    header = ["Player"] + [f"R{n}" for n in matrix["round_numbers"]] + ["Total"]
    rows = []
    for player in matrix["players"]:
        row = [player]
        for n in matrix["round_numbers"]:
            score = matrix["cells"].get((player, n))
            row.append("" if score is None else str(score))
        row.append(str(matrix["totals"][player]))
        rows.append(row)
    return header, rows


def draw_score_matrix(screen, font, x: int, y: int, matrix: dict, current_player=None,
                      name_width: int = 200, col_width: int = 110, row_height: int = 28) -> None:
    """Draws the player x round table. The current player's row is highlighted."""
    header, rows = matrix_table(matrix)
    if not rows:
        screen.blit(font.render("No scores yet", True, GREY), (x, y))
        return

    def column_x(index: int) -> int:
        return x if index == 0 else x + name_width + (index - 1) * col_width

    for i, text in enumerate(header):
        screen.blit(font.render(text, True, GREY), (column_x(i), y))

    for r, row in enumerate(rows, start=1):
        color = GOLD if row[0] == current_player else WHITE
        for i, text in enumerate(row):
            screen.blit(font.render(text, True, color), (column_x(i), y + r * row_height))


def draw_button(screen, font, rect, label: str, color=(80, 220, 120)):
    """Draws a button and returns its rect, so the caller can check mouse clicks against it."""
    pygame.draw.rect(screen, (30, 30, 50), rect, border_radius=8)
    pygame.draw.rect(screen, color, rect, width=2, border_radius=8)
    text = font.render(label, True, color)
    screen.blit(text, text.get_rect(center=rect.center))
    return rect
