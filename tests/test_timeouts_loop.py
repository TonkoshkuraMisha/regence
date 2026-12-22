# --- FILE: tests/test_timeouts_loop.py ---
"""
The timeout check isolates errors per game: one "broken" game must not stop
flags and cancellations in all the others (previously the whole pass ran in a single try and aborted on it).
Task 39.105: nor does a slow player, round or reconciliation - the pass takes at most TIMEOUT_PASS_MAX_GAMES games and
leaves the game_over sends, the follow-ups and the reconciliation to their own tasks.
"""

import asyncio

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

# --- Task 39.105: the pass never waits for players, rounds or the reconciliation ---------------------------------------

class StuckTabManager(DummyManager):
    """A connection manager where one player's tab is stuck: a send to them waits until released."""

    def __init__(self, stuck_user: int):
        super().__init__()
        self.stuck_user = stuck_user
        self.release = asyncio.Event()

    async def send_personal_message(self, message: dict, user_id: int):
        if user_id == self.stuck_user:
            await self.release.wait()
        self.sent.append((user_id, message))


def _game_over_to(manager: DummyManager) -> set[int]:
    return {uid for uid, msg in manager.sent if msg["event"] == "game_over"}


async def test_a_stuck_tab_does_not_hold_another_games_flag(finished, monkeypatch):
    """
    The cold audit of 21.12 (39.105): game_over went to White, then Black, inside the pass, and a stuck tab held each send
    up to WS_SEND_TIMEOUT_S - every other game whose flag fell in that tick waited behind it. Now the pass only records
    and the sends run in the background, both players of a game at once.
    """
    monkeypatch.setattr(state_manager, "followups_inline", False)
    await _flagged_game(101, 10, 20)
    await _flagged_game(102, 30, 40)
    manager = StuckTabManager(stuck_user=10)

    await asyncio.wait_for(state_manager.check_timeouts_once(manager, now_ms=NOW), 0.5)
    for _ in range(5):
        await asyncio.sleep(0)

    assert [game_id for game_id, _, _ in finished] == [101, 102]
    assert _game_over_to(manager) == {20, 30, 40}      # the other game's players, and the stuck player's opponent
    manager.release.set()
    await asyncio.wait_for(state_manager.settle_followups(), 1)
    assert _game_over_to(manager) == {10, 20, 30, 40}


async def test_a_first_move_no_show_pairs_the_next_round_off_the_pass(finished, monkeypatch):
    """39.105: the round a first-move no-show closes (_after_abort) used to be paired and launched inside the pass."""
    monkeypatch.setattr(state_manager, "followups_inline", False)
    release, rounds = asyncio.Event(), []

    async def slow_round(game_id):
        await release.wait()
        rounds.append(game_id)

    async def aborted(db, game_id, guard=None):
        return {"status": "aborted", "white_id": 10, "black_id": 20, "white_new_rating": 1500,
                "black_new_rating": 1500, "no_show": None}

    monkeypatch.setattr(state_manager, "_after_abort", slow_round)
    monkeypatch.setattr(state_manager, "abort_game", aborted)
    await state_manager.initialize_game(103, 10, 20, base_time_ms=60000, increment_ms=0)
    await state_manager.update_game_state(103, {"last_move_at": str(NOW - 60_000)})
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"103": NOW - 30_000})
    monkeypatch.setattr(state_manager.clock, "now_ms", lambda: NOW)
    manager = DummyManager()

    await asyncio.wait_for(state_manager.check_timeouts_once(manager, now_ms=NOW), 0.5)
    for _ in range(5):
        await asyncio.sleep(0)

    assert _game_over_to(manager) == {10, 20} and rounds == []      # game_over is out, the round still pairing
    release.set()
    await asyncio.wait_for(state_manager.settle_followups(), 1)
    assert rounds == [103]


async def test_a_pass_takes_the_oldest_due_games_up_to_the_limit(finished, monkeypatch):
    """39.105: a pass takes at most TIMEOUT_PASS_MAX_GAMES games, oldest deadline first; the rest go on the next tick."""
    monkeypatch.setattr(game_state_module, "TIMEOUT_PASS_MAX_GAMES", 2)
    for game_id, overdue_ms in ((104, 1000), (105, 3000), (106, 2000)):
        await _flagged_game(game_id, game_id * 10, game_id * 10 + 1)
        await state_manager.redis.zadd(GAME_DEADLINES_KEY, {str(game_id): NOW - overdue_ms})

    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)
    assert [game_id for game_id, _, _ in finished] == [105, 106]
    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW + 500)
    assert [game_id for game_id, _, _ in finished] == [105, 106, 104]


async def test_a_failing_game_gives_its_place_in_the_pass_to_others(finished, monkeypatch):
    """39.105: a failing game's deadline moves to the end of its pause, so with a limited pass it does not crowd out flags."""
    monkeypatch.setattr(game_state_module, "TIMEOUT_PASS_MAX_GAMES", 1)
    await _broken_game(107)
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"107": NOW - 9000})     # older than the flag below
    await _flagged_game(108, 10, 20)

    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)
    assert finished == []
    assert await state_manager.redis.zscore(GAME_DEADLINES_KEY, "107") == NOW + TIMEOUT_RETRY_BASE_MS
    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW + 1)
    assert finished == [(108, "0-1", "timeout")]


async def test_postponing_keeps_a_later_deadline_and_never_lists_a_finished_game():
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {"109": NOW + 60_000})
    await state_manager._postpone_deadline("109", NOW + 1000, NOW)
    await state_manager._postpone_deadline("110", NOW + 1000, NOW)
    assert await state_manager.redis.zscore(GAME_DEADLINES_KEY, "109") == NOW + 60_000
    assert await state_manager.redis.zscore(GAME_DEADLINES_KEY, "110") is None


async def test_the_loop_does_not_wait_for_a_slow_reconciliation(monkeypatch):
    """
    39.105: the reconciliation reads every running game one by one; it ran inside the pass, and the next ticks' flags waited.
    Now it is its own task, one at a time, and the loop stopping cancels it.
    """
    passes, reconciliations = [], []
    real_sleep = asyncio.sleep

    class Stop(BaseException):
        pass

    async def leader():
        return True

    async def once(manager):
        passes.append(1)

    async def nothing():
        return 0

    async def endless_reconciliation(manager):
        reconciliations.append(1)
        await asyncio.Event().wait()

    async def fake_sleep(seconds):
        await real_sleep(0)
        if len(passes) >= 5:
            raise Stop

    monkeypatch.setattr(state_manager, "_hold_timeouts_leadership", leader)
    monkeypatch.setattr(state_manager, "check_timeouts_once", once)
    monkeypatch.setattr(state_manager, "sync_pending_games", nothing)
    monkeypatch.setattr(state_manager, "_maybe_reconcile", endless_reconciliation)
    monkeypatch.setattr(state_manager, "_reconcile_task", None)
    monkeypatch.setattr(game_state_module.asyncio, "sleep", fake_sleep)

    with pytest.raises(Stop):
        await state_manager.check_timeouts_loop(DummyManager())
    await real_sleep(0)

    assert len(passes) == 5 and reconciliations == [1]
    assert state_manager._reconcile_task.cancelled()


async def test_a_failed_spectator_broadcast_is_logged_and_the_follow_up_still_runs(caplog):
    ran: list[str] = []

    class SpectatorsDown(DummyManager):
        async def broadcast_to_spectators(self, game_id: int, message: dict):
            raise ConnectionError("pubsub down")

    async def then():
        ran.append("then")

    manager = SpectatorsDown()
    await state_manager._deliver_game_over(manager, 111, (10, 20), {"event": "game_over", "game_id": 111}, then)
    assert _game_over_to(manager) == {10, 20} and ran == ["then"]
    assert "to its spectators failed" in caplog.text


async def test_a_failed_postpone_is_logged_and_the_pause_still_holds(finished, monkeypatch, caplog):
    await _flagged_game(112, 10, 20)
    state_manager._timeout_failures[112] = (2, NOW + 5000)

    async def redis_down(*args, **kwargs):
        raise ConnectionError("redis down")

    monkeypatch.setattr(state_manager.redis, "zadd", redis_down)
    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)
    assert finished == []                                        # the in-memory pause still skips it
    assert "Could not postpone the deadline of game 112" in caplog.text


async def test_a_failed_reconciliation_is_logged_not_lost(monkeypatch, caplog):
    async def broken(manager):
        raise RuntimeError("db down")

    monkeypatch.setattr(state_manager, "_maybe_reconcile", broken)
    await state_manager._reconcile_logged(DummyManager())
    assert "Redis/DB reconciliation failed" in caplog.text


async def test_a_game_in_its_pause_with_an_earlier_deadline_is_skipped_and_postponed(finished):
    """
    A move set a deadline before the end of the game's failure pause: the pass skips it and moves the deadline on - by at
    most TIMEOUT_RETRY_BASE_MS, since the pause lives only in this leader's memory (review of 39.105): a new leader checks
    the game within a second instead of waiting out a pause it cannot see.
    """
    await _flagged_game(113, 10, 20)
    state_manager._timeout_failures[113] = (2, NOW + 5000)

    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW)
    assert finished == []
    assert await state_manager.redis.zscore(GAME_DEADLINES_KEY, "113") == NOW + TIMEOUT_RETRY_BASE_MS

    state_manager._timeout_failures.clear()                      # a new leader: no failure in its memory
    await state_manager.check_timeouts_once(DummyManager(), now_ms=NOW + TIMEOUT_RETRY_BASE_MS)
    assert finished == [(113, "0-1", "timeout")]


async def test_a_first_move_abort_lost_to_a_move_sends_nothing(finished, monkeypatch):
    async def too_late(db, game_id, guard=None):
        return {"status": "error", "code": "abort_too_late"}

    monkeypatch.setattr(state_manager, "abort_game", too_late)
    await state_manager.initialize_game(114, 10, 20, base_time_ms=60000, increment_ms=0)
    await state_manager.update_game_state(114, {"last_move_at": str(NOW - 60_000)})
    monkeypatch.setattr(state_manager.clock, "now_ms", lambda: NOW)
    manager = DummyManager()

    assert not await state_manager.check_first_move_abort_timeout(None, 114, manager)
    assert manager.sent == []


async def test_a_background_failure_is_logged_with_its_name(monkeypatch, caplog):
    """Review of 39.105: work that raises past its own handling is logged with the task's name, not lost."""
    monkeypatch.setattr(state_manager, "followups_inline", False)

    async def broken():
        raise RuntimeError("session factory down")

    await state_manager._in_background(broken(), "followup:115")
    await asyncio.wait_for(state_manager.settle_followups(), 1)
    assert "Background task followup:115 failed" in caplog.text
