"""
How long a disconnected player may be away before losing depends on the game's time control (owner decision of
06.12.2026, task 41.33): 3 minutes in bullet and blitz, 5 in rapid, 10 in classical. A phone player who went to another
app for 5 minutes lost a classical game while one 3-minute rule held for every control.

Time is an input: each case sets the disconnect moment and asks the pure rule (evaluate_clock_expiry) "minute N - still
playing or over?", and checks the opponent's countdown (max_wait_ms) and the timeout loop's next deadline agree.
"""

import pytest

from src.services.game_state import (
    ABANDON_TIMEOUT_BY_CATEGORY,
    abandon_timeout_ms,
    evaluate_clock_expiry,
    next_timeout_deadline_ms,
    opponent_gone_fields,
)

MINUTE = 60_000
NOW = 10_000_000_000

# One control per category (base ms, increment ms), as rating.classify_time_control sorts them.
CONTROLS = {
    "bullet": (60_000, 0),
    "blitz": (300_000, 0),
    "rapid": (600_000, 5_000),
    "classical": (1_800_000, 10_000),
}
EXPECTED_MINUTES = {"bullet": 3, "blitz": 3, "rapid": 5, "classical": 10}


def _state(category: str, away_ms: int) -> dict:
    """Black is disconnected for away_ms; it is White's move, so Black's own clock is stopped."""
    base, inc = CONTROLS[category]
    return {
        "white_id": 1, "black_id": 2, "turn": "white", "board_fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        "base_time_ms": base, "increment_ms": inc, "state_version": 5,
        "white_time_ms": base, "black_time_ms": base, "last_move_at": NOW,
        "white_disconnected": "false", "black_disconnected": "true",
        "white_disconnect_started_at": 0, "black_disconnect_started_at": NOW - away_ms,
    }


@pytest.mark.parametrize("category", list(CONTROLS))
def test_the_timeout_follows_the_time_control(category):
    assert abandon_timeout_ms(_state(category, 0)) == EXPECTED_MINUTES[category] * MINUTE
    assert ABANDON_TIMEOUT_BY_CATEGORY[category] == EXPECTED_MINUTES[category] * MINUTE


@pytest.mark.parametrize("category", list(CONTROLS))
def test_a_second_before_the_limit_the_game_goes_on_at_the_limit_it_ends(category):
    limit = EXPECTED_MINUTES[category] * MINUTE
    assert evaluate_clock_expiry(_state(category, limit - 1000), NOW) is None
    assert evaluate_clock_expiry(_state(category, limit), NOW) == ("1-0", 1, "abandoned")


def test_minute_five_of_a_classical_game_is_not_lost_any_more():
    # The production case: about 5 minutes in another app.
    assert evaluate_clock_expiry(_state("classical", 5 * MINUTE), NOW) is None
    # A blitz game still ends after 3 minutes, as before.
    assert evaluate_clock_expiry(_state("blitz", 3 * MINUTE), NOW) == ("1-0", 1, "abandoned")


@pytest.mark.parametrize("category", list(CONTROLS))
def test_the_countdown_and_the_loop_deadline_use_the_same_limit(category):
    limit = EXPECTED_MINUTES[category] * MINUTE
    state = _state(category, 40_000)
    state["white_time_ms"] = 60 * MINUTE   # White's own flag is far away, so the absence is the next deadline
    # The remaining player's panel: what is left of the limit.
    assert opponent_gone_fields(state, "white", NOW)["max_wait_ms"] == limit - 40_000
    # The timeout loop wakes up exactly when the absence reaches the limit.
    assert next_timeout_deadline_ms(state) == NOW - 40_000 + limit
