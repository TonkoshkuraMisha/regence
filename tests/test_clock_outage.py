# --- FILE: tests/test_clock_outage.py ---
"""
Task 35.2: a server outage costs no player any time. After a heartbeat gap of OUTAGE_MIN_MS or more, every running
game's clock timestamps move forward by the gap (the clocks were frozen); a leader hand-over shorter than that changes
nothing; two processes starting at once compensate exactly once; a game recovered from the database after a Redis loss
restarts the mover's clock at the recovery moment. The heartbeat has its own task (task 39.39): a timeout pass slower than
OUTAGE_MIN_MS is not an outage, while Redis gone for that long still is. Time is a fake clock injected into the manager.
"""

import asyncio

import fakeredis.aioredis
import pytest

from src.db.session import make_session_factory
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import game_state as game_state_module
from src.services.game_state import (
    GAME_DEADLINES_KEY,
    HEARTBEAT_KEY,
    OUTAGE_LOCK_KEY,
    OUTAGE_LOCK_TTL_MS,
    OUTAGE_MIN_MS,
    evaluate_clock_expiry,
    next_timeout_deadline_ms,
    state_manager,
)
from tests.state_setup import set_state_fields

START_MS = 1_800_000_000_000


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self, now_ms: int):
        self.now = now_ms

    def now_ms(self) -> int:
        return self.now

    def advance(self, ms: int) -> None:
        self.now += ms


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock(START_MS)
    monkeypatch.setattr(state_manager, "clock", fake)
    return fake


@pytest.fixture
def real_redis(monkeypatch):
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(state_manager, "redis", client)
    monkeypatch.setattr(state_manager, "_missing_state_seen", set())
    monkeypatch.setattr(state_manager, "_outage_owed", False)
    return client


async def _running_game(game_id: int = 501) -> int:
    await state_manager.initialize_game(game_id, 51, 52, base_time_ms=60_000, increment_ms=0)
    return game_id


async def test_a_five_minute_outage_takes_no_time_and_drops_no_flag(clock, real_redis):
    gid = await _running_game()
    await state_manager.compensate_outage()
    for _ in range(20):  # White thinks for 10 s while the leader ticks every 0.5 s
        clock.advance(500)
        assert await state_manager.compensate_outage() == 0
    clock.advance(5 * 60_000)  # then the server is down for 5 minutes

    assert await state_manager.compensate_outage() == 5 * 60_000

    state = await state_manager.get_game_state(gid)
    expired = evaluate_clock_expiry(state, clock.now_ms())
    assert expired is None, "the flag must not fall because of our outage"
    # White has exactly the 10 s of thinking spent, not the outage.
    elapsed = clock.now_ms() - int(state["last_move_at"])
    assert elapsed == 10_000
    # The next wake-up is re-planned from the shifted clock (here the 30 s first-move no-show: 20 s left).
    deadline = await real_redis.zscore(GAME_DEADLINES_KEY, str(gid))
    assert deadline == next_timeout_deadline_ms(state) == clock.now_ms() + 20_000


async def test_a_short_gap_of_a_leader_hand_over_changes_nothing(clock, real_redis):
    gid = await _running_game()
    await state_manager.compensate_outage()
    before = (await state_manager.get_game_state(gid))["last_move_at"]
    clock.advance(OUTAGE_MIN_MS - 1)

    assert await state_manager.compensate_outage() == 0
    assert (await state_manager.get_game_state(gid))["last_move_at"] == before


async def test_disconnect_timers_move_with_the_clock(clock, real_redis):
    gid = await _running_game()
    await set_state_fields(gid, {"black_disconnect_started_at": START_MS})
    await state_manager.compensate_outage()
    clock.advance(60_000)

    await state_manager.compensate_outage()

    state = await state_manager.get_game_state(gid)
    assert int(state["black_disconnect_started_at"]) == START_MS + 60_000
    assert int(state["white_disconnect_started_at"]) == 0  # an unset timer stays unset


async def test_a_finished_game_is_not_touched(clock, real_redis):
    gid = await _running_game()
    await set_state_fields(gid, {"status": "completed"})
    before = (await state_manager.get_game_state(gid))["last_move_at"]
    await state_manager.compensate_outage()
    clock.advance(60_000)

    await state_manager.compensate_outage()

    assert (await state_manager.get_game_state(gid))["last_move_at"] == before


async def test_two_processes_starting_together_compensate_once(clock, real_redis):
    gid = await _running_game()
    await real_redis.set(HEARTBEAT_KEY, START_MS)
    clock.advance(120_000)
    before = int((await state_manager.get_game_state(gid))["last_move_at"])

    results = await asyncio.gather(state_manager.compensate_outage(), state_manager.compensate_outage())

    assert sorted(results) == [0, 120_000]
    assert int((await state_manager.get_game_state(gid))["last_move_at"]) == before + 120_000


async def test_the_first_start_only_writes_the_heartbeat(clock, real_redis):
    await _running_game()
    assert await state_manager.compensate_outage() == 0
    assert int(await real_redis.get(HEARTBEAT_KEY)) == START_MS


async def test_a_game_recovered_from_the_database_restarts_the_movers_clock(
        clock, real_redis, db_session, monkeypatch):
    monkeypatch.setattr(game_state_module, "AsyncSessionLocal", make_session_factory(db_session.bind))
    white = User(username="w_outage", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                 rapid_rating=1500, classical_rating=1500)
    black = User(username="b_outage", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                 rapid_rating=1500, classical_rating=1500)
    db_session.add_all([white, black])
    await db_session.commit()
    # The last copy in the database: White to move with 40 s, the move started 10 minutes before Redis was lost.
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=60_000, increment_ms=0, white_time_ms=40_000, black_time_ms=50_000, turn="w",
                state_version=4, last_move_at=START_MS - 600_000)
    db_session.add(game)
    await db_session.commit()

    state = await state_manager.get_game_state(game.id)  # the Redis hash is gone

    assert int(state["last_move_at"]) == START_MS
    assert evaluate_clock_expiry(state, clock.now_ms()) is None
    assert int(state["white_time_ms"]) == 40_000


async def _loops_until(condition, *loops) -> None:
    """Runs the loops until condition() holds (in real time they spin fast; the fake clock carries the server time)."""
    tasks = [asyncio.create_task(loop) for loop in loops]
    try:
        for _ in range(2_000):
            if condition():
                return
            await asyncio.sleep(0.002)
        pytest.fail("the loops never reached the condition")
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def test_a_slow_timeout_pass_is_not_an_outage(clock, real_redis, monkeypatch):
    # Task 39.39: the beat was the first step of the leader's pass, so a pass of 6 s (a lock wait, a follow-up, slow
    # spectators - while this process kept serving moves) was charged as an outage: every game got 6 s for nothing.
    gid = await _running_game()
    await state_manager.compensate_outage()                     # the start-up check
    before = int((await state_manager.get_game_state(gid))["last_move_at"])
    monkeypatch.setattr(game_state_module, "HEARTBEAT_EVERY_S", 0.001)
    monkeypatch.setattr(game_state_module, "TIMEOUT_TICK_S", 0.001)
    passes = []

    async def slow_pass(manager, now_ms=None):
        for _ in range(12):                                     # 6 s of server time inside one pass
            clock.advance(500)
            await asyncio.sleep(0.003)
        passes.append(clock.now_ms())

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(state_manager, "check_timeouts_once", slow_pass)
    monkeypatch.setattr(state_manager, "sync_pending_games", nothing)
    monkeypatch.setattr(state_manager, "_maybe_reconcile", nothing)

    await _loops_until(lambda: len(passes) >= 3, *state_manager.clock_loops(None))     # the loops main.py starts

    assert clock.now_ms() - START_MS >= 18_000                   # three slow passes went by...
    assert int((await state_manager.get_game_state(gid))["last_move_at"]) == before    # ...and no clock was moved...
    assert clock.now_ms() - int(await real_redis.get(HEARTBEAT_KEY)) < OUTAGE_MIN_MS  # ...because the beat kept going


async def test_a_lock_left_by_a_redis_drop_does_not_stop_the_heartbeat(clock, real_redis, monkeypatch):
    # Review of 39.39: Redis dropped inside the compensation, so its lock stayed for OUTAGE_LOCK_TTL_MS. Every beat used to
    # wait on it and write nothing, and when it expired the next beat took the lock's lifetime for an outage.
    gid = await _running_game()
    await state_manager.compensate_outage()
    before = int((await state_manager.get_game_state(gid))["last_move_at"])
    await real_redis.set(OUTAGE_LOCK_KEY, "a-process-that-lost-redis", px=OUTAGE_LOCK_TTL_MS)
    monkeypatch.setattr(game_state_module, "HEARTBEAT_EVERY_S", 0.001)
    ticks = []

    async def ticking():
        while True:
            clock.advance(500)
            ticks.append(1)
            await asyncio.sleep(0.003)

    await _loops_until(lambda: len(ticks) >= 20, state_manager.heartbeat_loop(), ticking())   # 10 s under the stale lock
    await real_redis.delete(OUTAGE_LOCK_KEY)                       # it expires
    assert await state_manager.compensate_outage(wait=False) == 0
    assert int((await state_manager.get_game_state(gid))["last_move_at"]) == before


async def test_a_beat_during_a_compensation_does_not_cancel_it(clock, real_redis):
    # The lock is taken in one transaction with the heartbeat's read: a beat of another process that finds the lock taken
    # writes the heartbeat, but the holder has already read the gap - it is paid exactly once.
    gid = await _running_game()
    await real_redis.set(HEARTBEAT_KEY, START_MS)
    clock.advance(120_000)
    before = int((await state_manager.get_game_state(gid))["last_move_at"])

    results = await asyncio.gather(state_manager.compensate_outage(), state_manager.compensate_outage(wait=False))

    assert sorted(results) == [0, 120_000]
    assert int((await state_manager.get_game_state(gid))["last_move_at"]) == before + 120_000


async def test_redis_gone_for_ten_seconds_is_still_an_outage(clock, real_redis, monkeypatch):
    # The process lives, but nobody can move without Redis: the first beat after it returns gives the time back.
    gid = await _running_game()
    await state_manager.compensate_outage()
    before = int((await state_manager.get_game_state(gid))["last_move_at"])
    monkeypatch.setattr(game_state_module, "HEARTBEAT_EVERY_S", 0.001)
    real_pipeline, real_set = real_redis.pipeline, real_redis.set
    beats: list[int] = []

    def unreachable_pipeline(*args, **kwargs):
        if clock.now_ms() - START_MS < 10_000:                  # every beat of these 10 s finds Redis gone
            clock.advance(500)
            raise ConnectionError("Redis is unreachable")
        return real_pipeline(*args, **kwargs)

    async def recorded_set(key, value, *args, **kwargs):
        if key == HEARTBEAT_KEY:
            beats.append(int(value))
        return await real_set(key, value, *args, **kwargs)

    monkeypatch.setattr(real_redis, "pipeline", unreachable_pipeline)
    monkeypatch.setattr(real_redis, "set", recorded_set)
    await _loops_until(lambda: bool(beats), state_manager.heartbeat_loop())

    assert beats[0] == START_MS + 10_000
    assert int((await state_manager.get_game_state(gid))["last_move_at"]) == before + 10_000


# --- Task 42.17: the screens learn about a compensation at once ---------------------------------------------------------

class _Recorder:
    """A GameNotifier that keeps what it was asked to send."""

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.personal: list[tuple[int, dict]] = []
        self.spectators: list[tuple[int, dict]] = []

    async def send_personal_message(self, message, user_id):
        if self.fail:
            raise ConnectionError("socket gone")
        self.personal.append((user_id, message))

    async def broadcast_to_spectators(self, game_id, message):
        self.spectators.append((game_id, message))


async def test_after_an_outage_both_players_and_the_spectators_get_the_shifted_clocks(clock, real_redis):
    gid = await _running_game()
    notifier = _Recorder()
    await state_manager.compensate_outage(notifier=notifier)
    for _ in range(20):  # White thinks for 10 s while the heartbeat beats every 0.5 s: no outage, nothing sent
        clock.advance(500)
        await state_manager.compensate_outage(notifier=notifier)
    assert notifier.personal == []
    clock.advance(5 * 60_000)   # the outage: the screens kept counting down, the server froze the clocks

    assert await state_manager.compensate_outage(notifier=notifier) == 5 * 60_000
    await state_manager.settle_followups()   # the sends run in the background

    state = await state_manager.get_game_state(gid)
    now = clock.now_ms()
    expected = {
        "event": "clock_sync", "game_id": gid, "state_version": int(state["state_version"]),
        "white_time_ms": game_state_module.live_clock_ms(state, "white", now),
        "black_time_ms": game_state_module.live_clock_ms(state, "black", now),
    }
    assert sorted(uid for uid, _ in notifier.personal) == [51, 52]
    assert all(message == expected for _, message in notifier.personal)
    assert notifier.spectators == [(gid, expected)]


async def test_no_compensation_sends_nothing(clock, real_redis):
    await _running_game()
    notifier = _Recorder()
    await state_manager.compensate_outage(notifier=notifier)
    clock.advance(OUTAGE_MIN_MS - 1)
    await state_manager.compensate_outage(notifier=notifier)
    await state_manager.settle_followups()
    assert notifier.personal == [] and notifier.spectators == []


async def test_a_failed_send_never_undoes_or_stops_the_compensation(clock, real_redis):
    gid = await _running_game()
    second = await _running_game(502)
    await state_manager.compensate_outage()
    before = {g: int((await state_manager.get_game_state(g))["last_move_at"]) for g in (gid, second)}
    clock.advance(60_000)

    assert await state_manager.compensate_outage(notifier=_Recorder(fail=True)) == 60_000
    await state_manager.settle_followups()   # the failing sends are logged, nothing is raised

    for g in (gid, second):
        assert int((await state_manager.get_game_state(g))["last_move_at"]) == before[g] + 60_000
    assert not await real_redis.exists(OUTAGE_LOCK_KEY)


def test_the_heartbeat_loop_carries_the_notifier():
    import inspect

    loops = state_manager.clock_loops(_Recorder())
    try:
        heartbeat = loops[0]
        assert inspect.getcoroutinelocals(heartbeat).get("notifier") is not None
    finally:
        for loop in loops:
            loop.close()


async def test_slow_sockets_never_delay_the_beat(clock, real_redis):
    # Review of #879: the sends ran inside the heartbeat; stalled sockets (2 s each) could hold the next beat past
    # OUTAGE_MIN_MS, which reads as a new outage and shifts every clock again.
    await _running_game()
    release = asyncio.Event()

    class Stalled(_Recorder):
        async def send_personal_message(self, message, user_id):
            await release.wait()
            await super().send_personal_message(message, user_id)

    notifier = Stalled()
    await state_manager.compensate_outage()
    clock.advance(60_000)

    assert await asyncio.wait_for(state_manager.compensate_outage(notifier=notifier), timeout=1) == 60_000
    assert notifier.personal == []           # the beat is done, the sends still wait for the sockets
    release.set()
    await state_manager.settle_followups()
    assert sorted(uid for uid, _ in notifier.personal) == [51, 52]


async def test_a_compensation_cut_short_by_a_redis_drop_never_moves_a_game_twice(clock, real_redis, monkeypatch):
    """
    Task 39.53: the games are moved one by one and the heartbeat is written last. Redis dropped after the first game:
    the heartbeat stayed old, and the next beat moved that game again by the longer gap. Now each game remembers up to
    when it was moved; the next beat moves only the games still behind, by their own gap.
    """
    first, second = await _running_game(601), await _running_game(602)
    await state_manager.compensate_outage()
    clock.advance(5 * 60_000)                  # the server is down for 5 minutes
    real_shift, real_set = state_manager._shift_game_clock, real_redis.set

    async def drop_after_the_first(game_id, *args):
        if game_id != first:
            raise ConnectionError("redis dropped")
        return await real_shift(game_id, *args)

    async def heartbeat_lost(name, value, *args, **kwargs):
        if name == HEARTBEAT_KEY:
            raise ConnectionError("redis dropped")
        return await real_set(name, value, *args, **kwargs)

    monkeypatch.setattr(state_manager, "_shift_game_clock", drop_after_the_first)
    monkeypatch.setattr(real_redis, "set", heartbeat_lost)
    with pytest.raises(ConnectionError):
        await state_manager.compensate_outage()
    monkeypatch.setattr(state_manager, "_shift_game_clock", real_shift)
    monkeypatch.setattr(real_redis, "set", real_set)

    clock.advance(500)                         # Redis is back: the next beat
    await state_manager.compensate_outage()
    for gid in (first, second):
        state = await state_manager.get_game_state(gid)
        # The first game was moved once, at the cut-short pass, and has run the half-second since; the second is moved
        # now by the same outage (task 39.208: the outage the pass recorded, not the time since - the half-second after
        # Redis came back was served, and both games pay it alike). Moved twice, the first would show 0 or less.
        assert clock.now_ms() - int(state["last_move_at"]) == 500, gid


async def test_a_mark_left_ahead_by_a_clock_stepped_back_does_not_hide_an_outage(clock, real_redis):
    """Review of 39.53: the wall clock stepped back (NTP) after a compensation; a real outage that follows still counts."""
    from src.services.game_state import OUTAGE_COMPENSATED_TO_FIELD

    gid = await _running_game(701)
    await state_manager.compensate_outage()
    # The clock went back 10 minutes after the last compensation: its mark is still ahead when the outage ends.
    await real_redis.hset(state_manager._get_key(gid), OUTAGE_COMPENSATED_TO_FIELD, str(clock.now_ms() + 10 * 60_000))
    clock.advance(5 * 60_000)
    assert await state_manager.compensate_outage() == 5 * 60_000
    state = await state_manager.get_game_state(gid)
    assert clock.now_ms() - int(state["last_move_at"]) == 0


async def test_a_holder_killed_mid_pass_leaves_the_rest_of_the_outage_to_the_next_one(clock, real_redis, monkeypatch):
    """
    External review 27.12 (task 39.208): the lock holder moved only some games, then died. The other processes kept
    beating while its lock lived (30 s), their heartbeat hid the gap, and the games left behind paid the outage from their
    own time. The holder records the outage with the lock; the next holder moves those games by that outage alone - not
    the ones already moved, and not a clock a move restarted after the outage.
    """
    first, second, third = await _running_game(801), await _running_game(802), await _running_game(803)
    await state_manager.compensate_outage()
    before = {gid: int((await state_manager.get_game_state(gid))["last_move_at"]) for gid in (first, second, third)}
    clock.advance(5 * 60_000)                                  # every process down for 5 minutes
    real_shift = state_manager._shift_game_clock
    moved: list[int] = []

    async def killed_after_one(game_id, *args):
        if moved:
            raise asyncio.CancelledError                       # the process dies here
        moved.append(game_id)
        return await real_shift(game_id, *args)

    async def nothing_released(*args):                         # a dead process releases nothing
        return False

    monkeypatch.setattr(state_manager, "_shift_game_clock", killed_after_one)
    monkeypatch.setattr(game_state_module, "delete_if_equal", nothing_released)
    with pytest.raises(asyncio.CancelledError):
        await state_manager.compensate_outage()
    monkeypatch.undo()
    monkeypatch.setattr(state_manager, "clock", clock)
    monkeypatch.setattr(state_manager, "redis", real_redis)
    done_first = moved[0]

    restarted = third if done_first != third else second       # a game left behind whose clock a move restarts
    for step in range(60):                                     # 30 s of the others' beats under the dead holder's lock
        clock.advance(500)
        assert await state_manager.compensate_outage(wait=False) == 0
        if step == 20:
            await real_redis.hset(state_manager._get_key(restarted), "last_move_at", str(clock.now_ms()))
    move_at = int((await state_manager.get_game_state(restarted))["last_move_at"])
    await real_redis.delete(OUTAGE_LOCK_KEY)                   # its lock expires
    assert await state_manager.compensate_outage(wait=False) == 5 * 60_000

    for gid in (first, second, third):
        now_at = int((await state_manager.get_game_state(gid))["last_move_at"])
        if gid == restarted:
            assert now_at == move_at, gid                      # restarted after the outage: nothing to move
        else:
            assert now_at == before[gid] + 5 * 60_000, gid     # moved exactly once, by the outage


async def test_a_slow_compensation_pass_does_not_read_as_the_next_outage(clock, real_redis, monkeypatch):
    """Task 39.208: the holder wrote the heartbeat with the time its pass began; a pass slower than OUTAGE_MIN_MS then
    looked like a new outage to the next beat, and every game was given the pass's time."""
    gid = await _running_game(811)
    await state_manager.compensate_outage()
    clock.advance(5 * 60_000)
    real_shift = state_manager._shift_game_clock

    async def slow(game_id, *args):
        clock.advance(OUTAGE_MIN_MS + 1_000)                  # the pass itself takes longer than an outage threshold
        return await real_shift(game_id, *args)

    monkeypatch.setattr(state_manager, "_shift_game_clock", slow)
    assert await state_manager.compensate_outage() == 5 * 60_000
    monkeypatch.setattr(state_manager, "_shift_game_clock", real_shift)
    moved_at = int((await state_manager.get_game_state(gid))["last_move_at"])
    clock.advance(500)
    assert await state_manager.compensate_outage(wait=False) == 0
    assert int((await state_manager.get_game_state(gid))["last_move_at"]) == moved_at


async def _a_holder_dies_after_one_game(clock, real_redis, monkeypatch) -> int:
    """The compensation's holder moves one game, then dies without releasing its lock; returns the game it moved."""
    real_shift, real_release = state_manager._shift_game_clock, game_state_module.delete_if_equal
    moved: list[int] = []

    async def killed_after_one(game_id, *args):
        if moved:
            raise asyncio.CancelledError
        moved.append(game_id)
        return await real_shift(game_id, *args)

    async def nothing_released(*args):
        return False

    monkeypatch.setattr(state_manager, "_shift_game_clock", killed_after_one)
    monkeypatch.setattr(game_state_module, "delete_if_equal", nothing_released)
    with pytest.raises(asyncio.CancelledError):
        await state_manager.compensate_outage()
    monkeypatch.setattr(state_manager, "_shift_game_clock", real_shift)
    monkeypatch.setattr(game_state_module, "delete_if_equal", real_release)
    return moved[0]


async def test_the_timeout_pass_under_a_dead_holder_s_lock_flags_no_game_owed_the_outage(clock, real_redis, monkeypatch):
    """Review of 39.208 (P1): while the dead holder's lock lives, the games it never reached kept their old deadlines - the
    first tick flagged them. The timeout pass pays a game's owed outage before it judges the game."""
    games = [await _running_game(gid) for gid in (821, 822, 823)]
    await state_manager.compensate_outage()
    clock.advance(5 * 60_000)
    await _a_holder_dies_after_one_game(clock, real_redis, monkeypatch)
    clock.advance(500)
    await state_manager.compensate_outage(wait=False)          # another process beats under the lock
    await state_manager.check_timeouts_once(_Recorder(), clock.now_ms())
    for gid in games:
        state = await state_manager.get_game_state(gid)
        assert state["status"] == "in_progress", gid
        assert clock.now_ms() - int(state["last_move_at"]) == 500, gid   # the outage is paid, the half-second is not


async def test_a_move_under_a_dead_holder_s_lock_does_not_pay_the_outage(clock, real_redis, monkeypatch):
    """Review of 39.208 (P1): a move in a game the dead holder never reached charged the outage to the mover."""
    games = [await _running_game(gid) for gid in (831, 832)]
    for gid in games:
        for ply, (user, move) in enumerate(((51, "e2e4"), (52, "e7e5"))):
            res = await state_manager.process_atomic_move(gid, user, f"c{gid}-{ply}", move)
            assert res["status"] == "success", res
    await state_manager.compensate_outage()
    for _ in range(4):                                         # White thinks 2 s while the processes beat
        clock.advance(500)
        await state_manager.compensate_outage(wait=False)
    clock.advance(5 * 60_000)                                  # then everything is down for 5 minutes
    paid = await _a_holder_dies_after_one_game(clock, real_redis, monkeypatch)
    behind = next(gid for gid in games if gid != paid)
    clock.advance(500)
    await state_manager.compensate_outage(wait=False)          # this process sees the outage still owed
    white_before = int((await state_manager.get_game_state(behind))["white_time_ms"])
    res = await state_manager.process_atomic_move(behind, 51, f"c{behind}-2", "g1f3")
    assert res["status"] == "success", res                     # not a flag
    assert white_before - int((await state_manager.get_game_state(behind))["white_time_ms"]) == 2_500


async def test_a_game_that_cannot_be_moved_holds_back_no_one_else(clock, real_redis):
    """Review of 39.208 (P2): one game failing for good (a corrupt hash) kept its outage owed for ever - replayed on every
    beat, and every later outage unpaid. It is logged and skipped; the others are paid and the outage is settled."""
    broken, fine = await _running_game(841), await _running_game(842)
    await state_manager.compensate_outage()
    before = int((await state_manager.get_game_state(fine))["last_move_at"])
    await real_redis.hset(state_manager._get_key(broken), "last_move_at", "not-a-number")
    clock.advance(5 * 60_000)
    assert await state_manager.compensate_outage() == 5 * 60_000
    assert int((await state_manager.get_game_state(fine))["last_move_at"]) == before + 5 * 60_000
    assert await real_redis.llen(game_state_module.OUTAGE_PENDING_KEY) == 0


async def test_two_outages_owed_are_paid_each_once(clock, real_redis, monkeypatch):
    """Review of 39.208: a holder dies mid-pass, then everything goes down again before anyone pays - the game the holder
    moved pays only the second outage, the others both."""
    games = [await _running_game(gid) for gid in (851, 852)]
    await state_manager.compensate_outage()
    before = {gid: int((await state_manager.get_game_state(gid))["last_move_at"]) for gid in games}
    clock.advance(5 * 60_000)
    paid = await _a_holder_dies_after_one_game(clock, real_redis, monkeypatch)
    clock.advance(500)
    await state_manager.compensate_outage(wait=False)          # one beat under the lock, then everything is down again
    clock.advance(2 * 60_000)
    await real_redis.delete(OUTAGE_LOCK_KEY)                   # the dead holder's lock has long expired
    assert await state_manager.compensate_outage() == 5 * 60_000 + 2 * 60_000
    for gid in games:
        state = await state_manager.get_game_state(gid)
        assert int(state["last_move_at"]) == before[gid] + 7 * 60_000, gid
        assert clock.now_ms() - int(state["last_move_at"]) == 500, gid    # only the served half-second counts
    assert paid in games


async def test_an_older_outage_replayed_after_a_later_one_was_paid_moves_nothing(clock, real_redis):
    """Review of 39.208 (P3): a second holder (the first's lock expired in a long pass) replays an older outage after the
    first paid it and a later one; a mark past that outage's end but not ahead of now means "already paid"."""
    from src.services.game_state import OUTAGE_COMPENSATED_TO_FIELD

    gid = await _running_game(861)
    start = clock.now_ms()
    await real_redis.hset(state_manager._get_key(gid), mapping={
        OUTAGE_COMPENSATED_TO_FIELD: str(start + 9 * 60_000),      # paid up to the later outage's end
        "last_move_at": str(start - 6 * 60_000),                   # a long think from before the older outage
    })
    clock.advance(10 * 60_000)
    assert await state_manager._shift_game_clock(gid, start - 5 * 60_000, start) is None


async def _with_two_moves(gid: int) -> int:
    await _running_game(gid)
    for ply, (user, move) in enumerate(((51, "e2e4"), (52, "e7e5"))):
        assert (await state_manager.process_atomic_move(gid, user, f"c{gid}-{ply}", move))["status"] == "success"
    return gid


async def test_a_move_the_holder_serves_during_its_own_pass_does_not_pay_the_outage(clock, real_redis, monkeypatch):
    """Second review of 39.208 (P2): the holder never marked the outage owed for itself - after Redis came back its
    earlier beats had all failed - so a move it served in a game its pass had not reached yet paid the outage."""
    first, second = await _with_two_moves(871), await _with_two_moves(872)
    await state_manager.compensate_outage()
    clock.advance(5 * 60_000)
    real_shift, results, started = state_manager._shift_game_clock, [], []

    async def a_move_arrives_meanwhile(game_id, *args):
        if not started:                                        # the pass's first game: a move lands in the other
            started.append(game_id)
            other = second if game_id == first else first
            results.append(await state_manager.process_atomic_move(other, 51, f"c{other}-2", "g1f3"))
        return await real_shift(game_id, *args)

    monkeypatch.setattr(state_manager, "_shift_game_clock", a_move_arrives_meanwhile)
    await state_manager.compensate_outage()
    assert results[0]["status"] == "success", results           # not a flag after the outage


async def test_a_game_end_claim_owed_an_outage_judges_the_paid_clocks(clock, real_redis, monkeypatch):
    """Second review of 39.208 (P3): an abandonment claim judged the absent player's timer before the owed outage was
    paid - the outage counted as absence."""
    games = [await _running_game(gid) for gid in (881, 882)]
    for gid in games:
        await set_state_fields(gid, {"black_disconnect_started_at": clock.now_ms()})
    await state_manager.compensate_outage()
    clock.advance(5 * 60_000)
    paid = await _a_holder_dies_after_one_game(clock, real_redis, monkeypatch)
    behind = next(gid for gid in games if gid != paid)
    clock.advance(500)

    def absent_for_a_minute(state):
        return clock.now_ms() - int(state["black_disconnect_started_at"]) >= 60_000

    assert await state_manager.claim_game_end(behind, "1-0", "abandoned", guard=absent_for_a_minute) is None
    assert (await state_manager.get_game_state(behind))["status"] == "in_progress"


async def test_a_failed_beat_makes_moves_pay_what_may_be_owed(clock, real_redis, monkeypatch):
    """Second review of 39.208 (P2): while beats fail (Redis gone) nothing tells this process an outage will be owed once
    Redis is back; a failed beat marks it, so its moves pay their game's share first until a beat says otherwise."""
    async def gone(*args, **kwargs):
        raise ConnectionError("redis gone")

    monkeypatch.setattr(state_manager, "compensate_outage", gone)
    monkeypatch.setattr(game_state_module, "HEARTBEAT_EVERY_S", 0.001)
    await _loops_until(lambda: state_manager._outage_owed, state_manager.heartbeat_loop())


async def test_a_redis_client_error_mid_pass_keeps_the_outage_owed(clock, real_redis, monkeypatch):
    """Review of 39.208: redis-py's own connection errors (not the built-in one) also mean Redis is gone - the pass stops
    and keeps the outage owed, never settles it with games unpaid."""
    from redis.exceptions import ConnectionError as RedisConnectionError

    first, second = await _running_game(891), await _running_game(892)
    await state_manager.compensate_outage()
    clock.advance(5 * 60_000)
    real_shift = state_manager._shift_game_clock

    async def drop_after_one(game_id, *args):
        if game_id != first:
            raise RedisConnectionError("connection reset")
        return await real_shift(game_id, *args)

    monkeypatch.setattr(state_manager, "_shift_game_clock", drop_after_one)
    with pytest.raises(RedisConnectionError):
        await state_manager.compensate_outage()
    assert await real_redis.llen(game_state_module.OUTAGE_PENDING_KEY) == 1
    assert second
