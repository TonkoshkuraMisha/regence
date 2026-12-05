"""
Pure rules of fair pairing (task 35.14, standard: "rating window widening over time, no pairing of blocked players,
colour from an injected random source").

The rating window of a lobby challenge widens while it waits: every WIDEN_EVERY_S seconds both bounds move by WIDEN_STEP,
at most by WIDEN_MAX in total, so a player who asked for close opponents still gets a game on a quiet evening (a range is
an order of choice, not a ban - project rule 7). The window of a player who has just come is used as sent. No database,
no Redis: src/services/matchmaker.py stores when the challenge was published and passes the wait in.
"""

import math

# Every this many seconds of waiting, each bound of the window moves by WIDEN_STEP rating points.
WIDEN_EVERY_S = 10
WIDEN_STEP = 50
# The window never widens by more than this on each side.
WIDEN_MAX = 500


def widened(window: tuple[int, int], waited_s: float, ceiling: int) -> tuple[int, int]:
    """
    The window of a challenge that has waited waited_s seconds: both bounds moved outwards by WIDEN_STEP per full
    WIDEN_EVERY_S, at most WIDEN_MAX; the lower bound stays at 0 or above, the upper at ceiling or below.
    """
    steps = max(0, math.floor(waited_s / WIDEN_EVERY_S))
    spread = min(WIDEN_MAX, steps * WIDEN_STEP)
    lo, hi = window
    return max(0, lo - spread), min(ceiling, hi + spread)
