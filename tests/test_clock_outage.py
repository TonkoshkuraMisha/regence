# --- FILE: tests/test_clock_outage.py ---
"""
Task 35.2: a server outage costs no player any time. After a heartbeat gap of OUTAGE_MIN_MS or more, every running
game's clock timestamps move forward by the gap (the clocks were frozen); a leader hand-over shorter than that changes
nothing; two processes starting at once compensate exactly once; a game recovered from the database after a Redis loss
restarts the mover's clock at the recovery moment. Time is a fake clock injected into the manager.
"""

import asyncio

import fakeredis.aioredis
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import game_state as game_state_module
from src.services.game_state import (
    GAME_DEADLINES_KEY,
    HEARTBEAT_KEY,
    OUTAGE_MIN_MS,
    evaluate_clock_expiry,
    next_timeout_deadline_ms,
    state_manager,
)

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
    await state_manager.update_game_state(gid, {"black_disconnect_started_at": START_MS})
    await state_manager.compensate_outage()
    clock.advance(60_000)

    await state_manager.compensate_outage()

    state = await state_manager.get_game_state(gid)
    assert int(state["black_disconnect_started_at"]) == START_MS + 60_000
    assert int(state["white_disconnect_started_at"]) == 0  # an unset timer stays unset


async def test_a_finished_game_is_not_touched(clock, real_redis):
    gid = await _running_game()
    await state_manager.update_game_state(gid, {"status": "completed"})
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
    monkeypatch.setattr(game_state_module, "AsyncSessionLocal", async_sessionmaker(db_session.bind, expire_on_commit=False))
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
