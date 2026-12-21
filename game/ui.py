
import pygame

from game.leaderboard_view import draw_leaderboard
from game.settings import (
    SCREEN_WIDTH,
    WHITE,
    GREEN,
    RED,
    HUD_COLOR,
    HUD_DIM,
    HUD_TEXT_IN_ROUND,
    LASER_OK_COLOR,
)


class GameUI:
    def __init__(self, screen_size=None):
        if screen_size is None:
            screen = pygame.display.get_surface()

            if screen is not None:
                screen_size = screen.get_size()
            else:
                screen_size = (SCREEN_WIDTH, SCREEN_HEIGHT)

        self.screen_width, self.screen_height = screen_size

        self.font = pygame.font.Font(None, 36)
        self.small_font = pygame.font.Font(None, 28)
        self.title_font = pygame.font.Font(None, 80)

    def draw_text(self, screen, text, x, y, color=WHITE, font=None):
        if font is None:
            font = self.font

        surface = font.render(str(text), True, color)
        screen.blit(surface, (x, y))

    def draw_hud(self, screen, scoring, remaining_time, duration=None, multiplier=1, laser_seen=None):
        """Minimal HUD in a thin top band, only projection-safe colours (no red).
        Left: score. Middle: time bar. Right: laser status text, then combo multiplier (only when > 1)."""
        summary = scoring.get_summary()

        if HUD_TEXT_IN_ROUND:
            score_surface = self.font.render(str(summary["score"]), True, HUD_COLOR)
            screen.blit(score_surface, (24, 12))

        if duration:
            bar_w = self.screen_width // 3
            bar_x = (self.screen_width - bar_w) // 2
            fill = int(bar_w * max(0.0, min(1.0, remaining_time / duration)))
            pygame.draw.rect(screen, HUD_DIM, (bar_x, 20, bar_w, 6))
            pygame.draw.rect(screen, HUD_COLOR, (bar_x, 20, fill, 6))

        # Laser status at the top right, as before. Colours have no red, so the projected text
        # can never be taken for the laser by the camera (a red "NOT DETECTED" would be).
        if not HUD_TEXT_IN_ROUND:
            return          # score, laser status, combo: on the camera stream page instead
        right = self.screen_width - 24
        if laser_seen is not None:
            text, color = ("LASER DETECTED", LASER_OK_COLOR) if laser_seen else ("LASER NOT DETECTED", HUD_COLOR)
            status = self.small_font.render(text, True, color)
            screen.blit(status, (right - status.get_width(), 16))
            right -= status.get_width() + 24

        if multiplier > 1:
            mult_surface = self.font.render(f"x{multiplier}", True, HUD_COLOR)
            screen.blit(mult_surface, (right - mult_surface.get_width(), 12))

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
