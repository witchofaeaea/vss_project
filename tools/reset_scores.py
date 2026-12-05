"""Clears the score table by moving session files to sessions/archive/.

Nothing is deleted. Run from the project root:
    python -m tools.reset_scores
"""
from game.simulation import SESSION_DIR
from backend.session_reader import archive_sessions


def main() -> int:
    target = archive_sessions(SESSION_DIR)
    if target is None:
        print("No sessions to archive. Score table is already empty.")
    else:
        print(f"Score table cleared. Old sessions moved to: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
