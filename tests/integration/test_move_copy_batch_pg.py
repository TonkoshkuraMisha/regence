"""
Task 40.7 (load run 10 of 01.01.2027) on a real PostgreSQL: the games-table copies after moves are written in batches
(game_state.write_db_copies) - one locking read and one executemany update for every game of the batch, not four round
trips per move. The rules of every copy hold for each row: a finished game and a row with a newer state_version are left
alone, a field the copy does not carry keeps its value, and two processes writing overlapping batches at once lock the
rows in id order, so they neither deadlock nor leave an older version on a row.
"""

import asyncio
import os

import pytest
from sqlalchemy import event, select

from src.models.game import Game, GameStatus
from src.models.user import User
from src.services.game_state import state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

FINAL_FEN = "8/8/8/8/8/8/8/K6k w - - 0 60"


async def _games(pg, count: int) -> list[int]:
    async with pg() as db:
        white, black = User(username="batch-white", hashed_password="pw"), User(username="batch-black", hashed_password="pw")
        db.add_all([white, black])
        await db.flush()
        games = [Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                      base_time_ms=180_000, increment_ms=2_000, state_version=0) for _ in range(count)]
        db.add_all(games)
        await db.commit()
        return [game.id for game in games]


def _move(version: int, fen: str | None = None) -> dict:
    return {"state_version": version, "turn": "white" if version % 2 == 0 else "black",
            "white_time_ms": 170_000 - version, "black_time_ms": 160_000 - version, "now_ms": 1_000 * version,
            "move_data": {"new_fen": fen or f"fen-after-{version}", "new_pgn": f"pgn-{version}"}}


async def test_a_batch_writes_each_row_by_the_rules_of_every_copy(pg):
    plain, finished, ahead, partial = await _games(pg, 4)
    async with pg() as db:
        row = await db.get(Game, finished)
        row.status, row.result, row.termination = GameStatus.COMPLETED, "1-0", "resignation"
        row.board_fen, row.state_version = FINAL_FEN, 9
        (await db.get(Game, ahead)).state_version = 12
        (await db.get(Game, partial)).board_fen = "kept-fen"
        await db.commit()
    without_fields = {"state_version": 3, "turn": "black", "move_data": {}}
    async with pg() as db:
        await state_manager.write_db_copies(db, {plain: _move(5), finished: _move(9), ahead: _move(11),
                                                 partial: without_fields})
    async with pg() as db:
        rows = {row.id: row for row in (await db.execute(select(Game))).scalars()}
    assert (rows[plain].state_version, rows[plain].board_fen, rows[plain].pgn, rows[plain].turn) == (
        5, "fen-after-5", "pgn-5", "b")
    assert (rows[plain].white_time_ms, rows[plain].black_time_ms, rows[plain].last_move_at) == (169_995, 159_995, 5_000)
    assert (rows[finished].status, rows[finished].board_fen) == (GameStatus.COMPLETED, FINAL_FEN)
    assert rows[ahead].state_version == 12 and rows[ahead].pgn is None        # the older copy was not applied
    assert (rows[partial].state_version, rows[partial].board_fen, rows[partial].turn) == (3, "kept-fen", "b")


async def test_a_batch_is_one_read_and_one_update_however_many_games(pg):
    game_ids = await _games(pg, 20)
    statements: list[str] = []
    async with pg() as db:
        engine = db.get_bind().sync_engine if hasattr(db.get_bind(), "sync_engine") else db.get_bind()

        def note(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement.split()[0].upper())

        event.listen(engine, "before_cursor_execute", note)
        try:
            await state_manager.write_db_copies(db, {game_id: _move(1) for game_id in game_ids})
        finally:
            event.remove(engine, "before_cursor_execute", note)
    assert statements == ["SELECT", "UPDATE"]
    async with pg() as db:
        versions = (await db.execute(select(Game.state_version))).scalars().all()
    assert versions == [1] * 20


async def test_two_processes_overlapping_batches_neither_deadlock_nor_go_back(pg):
    game_ids = await _games(pg, 30)

    async def batch(version: int, order: list[int]) -> None:
        async with pg() as db:
            await state_manager.write_db_copies(db, {game_id: _move(version) for game_id in order})

    for _ in range(5):
        # Two processes with the same games queued in opposite orders: a lock order from the queue could deadlock.
        await asyncio.wait_for(asyncio.gather(batch(7, game_ids), batch(8, list(reversed(game_ids)))), timeout=20)
    async with pg() as db:
        versions = (await db.execute(select(Game.state_version))).scalars().all()
    assert versions == [8] * 30   # whichever committed first, the older version never replaced the newer
