# --- FILE: scripts/make_anticheat_thresholds.py ---
"""
Prints an AC_THRESHOLDS line for the server's .env (task 41.17): the anti-cheat thresholds with a random shift.

Why: the default thresholds (src/core/anticheat_thresholds.py) were in the public repository until 03.12.2026, so the
production server uses its own values that nobody else has seen. Every number moves by up to MAX_SHIFT of its default
(cryptographic randomness, secrets.SystemRandom), small enough that the detector keeps its tuning; the result is checked
by the same validator the server uses, and a draw that breaks the tier order is drawn again.

Run on the server and append the output to .env (do not commit it, do not paste it into chats):
    uv run python scripts/make_anticheat_thresholds.py >> .env
"""

import json
import random
import secrets
import sys
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.core.anticheat_thresholds import AntiCheatThresholds  # noqa: E402

# The largest relative shift of one number from its default.
MAX_SHIFT = 0.12
# Draws before giving up (a draw that breaks the tier order is repeated; in practice the first one passes).
MAX_DRAWS = 100


def draw_thresholds(rng: random.Random | None = None) -> AntiCheatThresholds:
    """A valid thresholds block with every number shifted randomly by up to MAX_SHIFT from its default."""
    rng = rng or secrets.SystemRandom()
    defaults = AntiCheatThresholds().model_dump()
    for _ in range(MAX_DRAWS):
        values: dict[str, float | int] = {}
        for name, value in defaults.items():
            shifted = value * (1 + rng.uniform(-MAX_SHIFT, MAX_SHIFT))
            values[name] = max(1, round(shifted)) if isinstance(value, int) else round(shifted, 3)
        try:
            return AntiCheatThresholds(**values)
        except ValidationError:
            continue
    raise RuntimeError("could not draw a consistent thresholds block")


def main() -> None:
    """Prints the .env line."""
    block = draw_thresholds()
    # Single quotes: python-dotenv and docker compose env_file both take the JSON inside literally.
    print(f"AC_THRESHOLDS='{json.dumps(block.model_dump(), separators=(',', ':'))}'")


if __name__ == "__main__":
    main()
