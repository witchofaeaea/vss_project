
import pygame

from game.leaderboard_view import draw_leaderboard
from game.settings import (
    SCREEN_WIDTH,
    WHITE,
    GREEN,
    RED
)


class GameUI:
    def __init__(self, screen_size=None):
        if screen_size is None:
            screen = pygame.display.get_surface()

            if screen is not None:
                screen_size = screen.get_size()
            else:
                screen_size = (SCREEN_WIDTH, 864)

        self.screen_width, self.screen_height = screen_size

        self.font = pygame.font.Font(None, 36)
        self.small_font = pygame.font.Font(None, 28)
        self.title_font = pygame.font.Font(None, 80)

    def draw_text(self, screen, text, x, y, color=WHITE, font=None):
        if font is None:
            font = self.font

        surface = font.render(str(text), True, color)
        screen.blit(surface, (x, y))

    def draw_hud(self, screen, scoring, remaining_time):
        summary = scoring.get_summary()

        level = min(5, (summary["hits"] // 3) + 1)

        self.draw_text(
            screen,
            f"Score: {summary['score']}",
            30, 25
        )

        self.draw_text(
            screen,
            f"Time: {max(0, remaining_time):.1f}s",
            self.screen_width // 2 - 60, 25
        )

        self.draw_text(
            screen,
            f"Level: {level}",
            self.screen_width // 2 - 60, 65,
            GREEN
        )

        self.draw_text(
            screen,
            f"Hits: {summary['hits']}",
            self.screen_width - 250, 25,
            GREEN
        )

        self.draw_text(
            screen,
            f"Misses: {summary['misses']}",
            self.screen_width - 250, 65,
            RED
        )

        self.draw_text(
            screen,
            f"Accuracy: {summary['accuracy']}%",
            30, 65
        )

        self.draw_text(
            screen,
            f"Avg. Reaction: {summary['average_reaction_time_ms']:.0f} ms",
            30, 105,
            WHITE,
            self.small_font
        )

    def draw_game_over(self, screen, scoring, leaderboard_rows=None):
        summary = scoring.get_summary()

        overlay = pygame.Surface(
            (self.screen_width, self.screen_height),
            pygame.SRCALPHA
        )
        overlay.fill((0, 0, 0, 190))
        screen.blit(overlay, (0, 0))

        center_x = self.screen_width // 2
        center_y = self.screen_height // 2

        title = self.title_font.render(
            "GAME OVER", True, WHITE
        )
        screen.blit(
            title,
            title.get_rect(center=(center_x, center_y - 130))
        )

        self.draw_text(
            screen,
            f"Final Score: {summary['score']}",
            center_x - 100, center_y - 40
        )

        self.draw_text(
            screen,
            f"Hits: {summary['hits']}   Misses: {summary['misses']}",
            center_x - 130, center_y + 10
        )

        self.draw_text(
            screen,
            f"Accuracy: {summary['accuracy']}%",
            center_x - 100, center_y + 60
        )

        self.draw_text(
            screen,
            "Press ESC to exit",
            center_x - 100, center_y + 130,
            GREEN,
            self.small_font
        )

        if leaderboard_rows:
            self.draw_text(
                screen,
                "TOP SCORES",
                center_x - 100, center_y + 180,
                WHITE,
                self.small_font
            )
            draw_leaderboard(
                screen, self.small_font,
                center_x - 150, center_y + 210,
                leaderboard_rows,
                line_height=28,
            )
