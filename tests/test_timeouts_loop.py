# --- FILE: tests/test_timeouts_loop.py ---
"""
The timeout check isolates errors per game: one "broken" game must not stop
flags and cancellations in all the others (previously the whole pass ran in a single try and aborted on it).
"""

import pytest

from src.services import game_state as game_state_module
from src.services.game_state import (
    GAME_DEADLINES_KEY,
    TIMEOUT_RETRY_BASE_MS,
    TIMEOUT_RETRY_MAX_MS,
    state_manager,
)

NOW = 10_000_000


class DummyManager:
    def __init__(self):
        self.sent: list[tuple[int, dict]] = []

    async def send_personal_message(self, message: dict, user_id: int):
        self.sent.append((user_id, message))

    async def broadcast_to_spectators(self, game_id: int, message: dict):
        pass


class _NoDbSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def finished(monkeypatch) -> list[tuple[int, str, str]]:
    """Replaces writing the result to the DB: the test checks the loop, not finish_game."""
    calls: list[tuple[int, str, str]] = []

    async def no_followup() -> None:
        return None

    async def fake_finish_game(db, game_id, result, termination="unknown", final_pgn=None):
        calls.append((game_id, result, termination))
        return {"white_delta": 0, "black_delta": 0}, no_followup

    monkeypatch.setattr(state_manager, "finish_game_deferred", fake_finish_game)
    monkeypatch.setattr(game_state_module, "AsyncSessionLocal", _NoDbSession)
    monkeypatch.setattr(state_manager, "_timeout_failures", {})
    return calls


async def _flagged_game(game_id: int, white_id: int, black_id: int) -> None:
    """A game where White (to move) has run out of time."""
    await state_manager.initialize_game(game_id, white_id, black_id, base_time_ms=60000, increment_ms=0)
    await state_manager.update_game_state(game_id, {
        "state_version": "4", "white_time_ms": "1000", "last_move_at": str(NOW - 5000),
    })
    # update_game_state does not touch the deadline (production code changes it only for draw/rematch
    # offers) - the test edits the time manually, so it moves the deadline to the real flag itself.
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {str(game_id): NOW - 4000})


async def _broken_game(game_id: int) -> None:
    await state_manager.initialize_game(game_id, 1, 2, base_time_ms=60000, increment_ms=0)
    await state_manager.update_game_state(game_id, {"state_version": "4", "white_id": "broken"})
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {str(game_id): NOW})


async def test_broken_game_does_not_block_flags_in_other_games(finished):
    await _broken_game(91)
    await _flagged_game(92, 10, 20)

    manager = DummyManager()
    await state_manager.check_timeouts_once(manager, now_ms=NOW)

    assert finished == [(92, "0-1", "timeout")]
    assert {uid for uid, msg in manager.sent if msg["event"] == "game_over"} == {10, 20}
    assert state_manager._timeout_failures[91][0] == 1


async def test_failing_game_is_retried_with_backoff_and_recovers(finished):
    await _broken_game(93)
    manager = DummyManager()

    await state_manager.check_timeouts_once(manager, now_ms=NOW)
    assert state_manager._timeout_failures[93] == (1, NOW + TIMEOUT_RETRY_BASE_MS)

    # The state was repaired (or the DB failure passed), and meanwhile White's flag fell.
    await state_manager.update_game_state(93, {
        "white_id": "1", "white_time_ms": "1000", "last_move_at": str(NOW - 5000),
    })

    await state_manager.check_timeouts_once(manager, now_ms=NOW + TIMEOUT_RETRY_BASE_MS // 2)
    assert finished == []  # the pause has not elapsed yet - leave the game alone

    await state_manager.check_timeouts_once(manager, now_ms=NOW + TIMEOUT_RETRY_BASE_MS)
    assert finished == [(93, "0-1", "timeout")]
    assert 93 not in state_manager._timeout_failures


async def test_backoff_grows_and_is_capped(finished):
    for _ in range(12):
        state_manager._record_timeout_failure(94, NOW)
    count, retry_at = state_manager._timeout_failures[94]
    assert count == 12
    assert retry_at == NOW + TIMEOUT_RETRY_MAX_MS


async def test_broken_game_stays_active_for_later_retries(finished):
    """A game with an error is not dropped: otherwise all games would be lost on a temporary DB failure."""
    await _broken_game(95)
    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)
    assert "95" in await state_manager.redis.smembers("active_games")


async def test_malformed_active_game_id_is_removed(finished):
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"not-a-number": NOW})
    await _flagged_game(96, 30, 40)

    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)

    assert "not-a-number" not in await state_manager.redis.zrangebyscore(GAME_DEADLINES_KEY, "-inf", "+inf")
    assert finished == [(96, "0-1", "timeout")]


async def test_failure_counters_of_finished_games_are_dropped(finished):
    state_manager._timeout_failures[97] = (3, NOW + 5000)  # game 97 is no longer among the active ones
    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)
    assert 97 not in state_manager._timeout_failures


async def test_games_far_from_deadline_are_not_touched(finished):
    """
    A game with a deadline far in the future must not be processed - that is the point of switching
    from a full scan of active_games to ZRANGEBYSCORE over GAME_DEADLINES_KEY. The state of this
    game is "broken" (it would fail on a real check attempt) - if the loop touches it, the test
    will notice via the failure counter.
    """
    await state_manager.initialize_game(98, 1, 2, base_time_ms=600000, increment_ms=0)
    await state_manager.update_game_state(98, {"white_id": "broken"})
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"98": NOW + 600000})

    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)

    assert finished == []
    assert 98 not in state_manager._timeout_failures


@pytest.mark.parametrize(("hourglass", "black_after"), [(False, 60_000), (True, 61_000)])
async def test_a_flag_found_by_the_loop_leaves_the_clocks_a_move_would(finished, hourglass, black_after):
    """
    Audit 39.84: a flag the timeout loop found kept the flagged side's remainder from the last move (1000 ms here), while
    a flag found on a move attempt zeroes it (and in an hourglass game hands that time to the opponent). Both paths now
    leave the same final clocks.
    """
    await _flagged_game(95, 10, 20)
    if hourglass:
        await state_manager.update_game_state(95, {"hourglass": "1"})

    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)

    state = await state_manager.get_game_state(95)
    assert finished == [(95, "0-1", "timeout")]
    assert (int(state["white_time_ms"]), int(state["black_time_ms"])) == (0, black_after)
