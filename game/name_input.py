"""Start screen: pick a player from the names of this score period, or type a new name.

Keys: UP/DOWN move through the list, typing letters writes a new name, Backspace deletes,
ENTER starts the game. If nothing is typed, ENTER uses the highlighted name.
Closing the window returns None.
"""
import pygame

DEFAULT_NAME = "Player"
MAX_LENGTH = 15
WHITE = (255, 255, 255)
GREY = (160, 160, 160)
GREEN = (80, 220, 120)
GOLD = (255, 200, 60)


def apply_key(text: str, event) -> str:
    """New text after one key press (pure logic)."""
    if event.key == pygame.K_BACKSPACE:
        return text[:-1]
    if getattr(event, "unicode", "") and event.unicode.isprintable() and len(text) < MAX_LENGTH:
        return text + event.unicode
    return text


def clean_name(text: str) -> str:
    name = " ".join(text.split())  # trims and collapses spaces
    return name or DEFAULT_NAME


def choose_name(text: str, known: list, index: int) -> str:
    """Typed name wins. Otherwise the highlighted known name. Otherwise the default."""
    if text.strip():
        return clean_name(text)
    if known:
        return known[max(0, min(index, len(known) - 1))]
    return DEFAULT_NAME


def ask_player_name(screen, clock, title_font, font, width: int, height: int, known=()):
    """Blocks until ENTER. Returns the chosen name, or None if the window was closed."""
    known = list(known)
    text = ""
    index = 0
    pygame.key.start_text_input()
    try:
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return None
                if event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        return choose_name(text, known, index)
                    if event.key == pygame.K_UP and known:
                        index = (index - 1) % len(known)
                    elif event.key == pygame.K_DOWN and known:
                        index = (index + 1) % len(known)
                    else:
                        text = apply_key(text, event)

            screen.fill((10, 10, 30))
            title = title_font.render("Virtual Shooting Simulator", True, WHITE)
            screen.blit(title, title.get_rect(center=(width // 2, 120)))

            hint = font.render("Type a new name, or pick one with UP/DOWN. ENTER = start", True, GREY)
            screen.blit(hint, hint.get_rect(center=(width // 2, 200)))

            y = 250
            if known:
                for i, name in enumerate(known):
                    selected = i == index and not text.strip()
                    label = font.render(("> " if selected else "  ") + name, True, GOLD if selected else WHITE)
                    screen.blit(label, label.get_rect(center=(width // 2, y)))
                    y += 32
                y += 20

            box = font.render("New name: " + text + "_", True, GREEN)
            screen.blit(box, box.get_rect(center=(width // 2, max(y, 450))))

            pygame.display.flip()
            clock.tick(30)
    finally:
        pygame.key.stop_text_input()
