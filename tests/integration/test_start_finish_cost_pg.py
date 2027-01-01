"""
The database cost of a game's start and finish on real PostgreSQL and Redis (task 40.7, G-8).

The load test showed that 200 games starting or finishing together hold the API's event loop long enough to push the
moves of other games past 50 ms: each start and finish is CPU spent on the loop, and most of it is per statement. These
tests pin the number of statements of a start by invitation and of a finish by resignation, so a change that adds a round
trip per player or per move shows here and not in the next load test, and they prove the batched writes on PostgreSQL
itself: the moves of a game in one bulk INSERT that asks no ids back (telemetry rows of two key sets included), both
players' "game finished" events in one INSERT that skips a row already recorded that day.
"""

import json
import os
from datetime import date

import pytest
from sqlalchemy import event, func, select

from src.models.move import Move
from src.models.product_event import ProductEvent
from src.models.user import User
from src.services import product_metrics
from src.services.game_state import state_manager
from src.services.matchmaker import matchmaker

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

# The statements measured on 01.01.2027 after task 40.7 with a rated game of two fresh players (before it: start 12,
# finish 15). A start reads both players' accounts, rows and live slots once each; a finish writes every move in one
# statement and both events in one (inside its savepoint: SAVEPOINT, INSERT, RELEASE).
START_STATEMENTS_MAX = 9
FINISH_STATEMENTS_MAX = 12
OPENING = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"]


async def _players(pg, *names: str) -> list[int]:
    async with pg() as db:
        users = [User(username=name, hashed_password="pw") for name in names]
        db.add_all(users)
        await db.commit()
        return [user.id for user in users]


async def _start(pg, white: int, black: int) -> int:
    invite = await matchmaker.create_private_invite(user_id=white, username="w", rating=1500, base_time_ms=600_000,
                                                    increment_ms=0, color_pref="white", rated=True)
    async with pg() as db:
        return int((await matchmaker.start_game_from_invite(invite["code"], black, None, db=db))["game_id"])


async def _play_and_resign(pg, game_id: int, white: int, black: int) -> None:
    for ply, move in enumerate(OPENING):
        res = await state_manager.process_atomic_move(game_id, white if ply % 2 == 0 else black, f"c{ply}", move, ply)
        assert res["status"] == "success", res
    assert await state_manager.claim_game_end(game_id, "0-1", "resignation")


class _Statements:
    """Counts the statements the engine sends while active."""

    def __init__(self, engine):
        self.engine, self.sent = engine, []

    def _on(self, conn, cursor, statement, *rest):
        self.sent.append(statement)

    def __enter__(self):
        event.listen(self.engine, "before_cursor_execute", self._on)
        return self

    def __exit__(self, *exc):
        event.remove(self.engine, "before_cursor_execute", self._on)


async def _engine(pg):
    async with pg() as db:
        return (await db.connection()).engine.sync_engine


async def test_a_start_and_a_finish_stay_within_their_statement_budget(pg, real_redis, monkeypatch):
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    white, black = await _players(pg, "cost_w", "cost_b")
    engine = await _engine(pg)

    with _Statements(engine) as start:
        game_id = await _start(pg, white, black)
    await _play_and_resign(pg, game_id, white, black)
    with _Statements(engine) as finish:
        async with pg() as db:
            updates, _followup = await state_manager.finish_game_deferred(db, game_id, "0-1", termination="resignation")

    assert len(start.sent) <= START_STATEMENTS_MAX, start.sent
    assert len(finish.sent) <= FINISH_STATEMENTS_MAX, finish.sent
    # One INSERT for all the moves, one for both players' events.
    (moves_insert,) = [s for s in finish.sent if s.startswith("INSERT INTO moves")]
    # A bulk INSERT asks nothing back: ORM objects through the unit of work would need their ids (RETURNING) - the
    # per-object cost task 40.7 removed.
    assert "RETURNING" not in moves_insert
    assert sum(s.startswith("INSERT INTO product_events") for s in finish.sent) == 1
    assert updates["black_delta"] > 0
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Move).where(Move.game_id == game_id)) == len(OPENING)
        kinds = (await db.execute(select(ProductEvent.user_id, ProductEvent.kind))).all()
    assert sorted(kinds) == sorted([(white, product_metrics.GAME_FINISHED), (black, product_metrics.GAME_FINISHED)])


async def test_a_second_game_the_same_day_records_its_finish(pg, real_redis, monkeypatch):
    """The day's events already exist: the INSERT skips them (ON CONFLICT DO NOTHING), the finish itself commits."""
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    monkeypatch.setattr(product_metrics, "utc_today", lambda: date(2027, 1, 1))   # both finishes on one day
    white, black = await _players(pg, "day_w", "day_b")
    for _ in range(2):
        game_id = await _start(pg, white, black)
        await _play_and_resign(pg, game_id, white, black)
        async with pg() as db:
            await state_manager.finish_game(db, game_id, "0-1", termination="resignation")
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ProductEvent)) == 2
        finished = await db.scalar(select(func.count()).select_from(Move))
    assert finished == 2 * len(OPENING)


async def test_telemetry_rows_of_two_key_sets_are_all_written(pg, real_redis, monkeypatch):
    """
    After a rollback to an older release, or a Redis recovery mid-game, one game's telemetry can hold rows with different
    keys: the bulk INSERT writes them in batches by key set, and a missing key takes the column's default.
    """
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    white, black = await _players(pg, "keys_w", "keys_b")
    game_id = await _start(pg, white, black)
    await _play_and_resign(pg, game_id, white, black)
    key = f"game:{game_id}:moves"
    rows = await real_redis.lrange(key, 0, -1)
    old = json.loads(rows[0])
    for dropped in ("network_lag_ms", "is_premove", "clock_after_ms"):
        old.pop(dropped, None)
    await real_redis.lset(key, 0, json.dumps({**old, "future_key": 1}))
    async with pg() as db:
        await state_manager.finish_game(db, game_id, "0-1", termination="resignation")
    async with pg() as db:
        moves = (await db.scalars(select(Move).where(Move.game_id == game_id).order_by(Move.id))).all()
    assert len(moves) == len(OPENING)
    assert moves[0].network_lag_ms == 0 and moves[0].is_premove is False and moves[0].clock_after_ms is None
    assert moves[1].clock_after_ms is not None
