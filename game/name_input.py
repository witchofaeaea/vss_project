"""Start screen: asks for the player name before the game starts.

Keyboard only: type letters, Backspace deletes, Enter starts the game.
An empty name becomes "Player". Used by game/main.py before the game loop.
"""
import pygame

DEFAULT_NAME = "Player"
MAX_LENGTH = 15
WHITE = (255, 255, 255)
GREY = (160, 160, 160)
GREEN = (80, 220, 120)


def apply_key(text: str, event) -> str:
    """Returns the new text after one key press (pure logic, testable without a window)."""
    if event.key == pygame.K_BACKSPACE:
        return text[:-1]
    if getattr(event, "unicode", "") and event.unicode.isprintable() and len(text) < MAX_LENGTH:
        return text + event.unicode
    return text


def clean_name(text: str) -> str:
    name = " ".join(text.split())  # trims and collapses spaces
    return name or DEFAULT_NAME


def ask_player_name(screen, clock, title_font, font, width: int, height: int) -> str:
    """Blocks until Enter is pressed. Closing the window returns the default name."""
    text = ""
    pygame.key.start_text_input()
    try:
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return DEFAULT_NAME
                if event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        return clean_name(text)
                    text = apply_key(text, event)

            screen.fill((10, 10, 30))
            title = title_font.render("VSS", True, WHITE)
            screen.blit(title, title.get_rect(center=(width // 2, height // 2 - 150)))
            prompt = font.render("Enter player name, then press ENTER", True, GREY)
            screen.blit(prompt, prompt.get_rect(center=(width // 2, height // 2 - 40)))
            box = font.render(text + "_", True, GREEN)
            screen.blit(box, box.get_rect(center=(width // 2, height // 2 + 20)))
            pygame.display.flip()
            clock.tick(30)
    finally:
        pygame.key.stop_text_input()
