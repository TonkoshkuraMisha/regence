"""
Task 40.7 on a real PostgreSQL: the games-table copy after a move is written behind the move (game_state.queue_db_copy),
in its own session, under the row lock every copy and the finish take. A row the finish holds is skipped and the copy
retried each batch (SKIP LOCKED, review of #1954) - the move action does not wait for it - and once the finish commits,
the copy leaves the finished row as it is. Copies queued while one is held back end with the newest on the row (the skip
of a replaced copy itself is proved in tests/test_ws_actions.py).
"""

import asyncio
import os

import pytest
from sqlalchemy import select

from src.models.game import Game, GameStatus
from src.models.user import User
from src.services.game_state import state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# Long enough for a blocked copy to show that it waits, short enough for the suite.
BLOCKED_PROBE_S = 0.5
FINAL_FEN = "8/8/8/8/8/8/8/K6k w - - 0 60"
# The recorded PGN of a finish (headers, clocks) - a move copy carries only the raw move list.
FINAL_PGN = '[Event "Regence"]\n\n1. e4 { [%clk 0:02:58] } 1-0'


async def _game(pg) -> int:
    async with pg() as db:
        white, black = User(username="copy-white", hashed_password="pw"), User(username="copy-black", hashed_password="pw")
        db.add_all([white, black])
        await db.flush()
        game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                    base_time_ms=180_000, increment_ms=2_000, state_version=0)
        db.add(game)
        await db.commit()
        return game.id


def _move(version: int) -> dict:
    return {"state_version": version, "turn": "white" if version % 2 == 0 else "black",
            "white_time_ms": 170_000, "black_time_ms": 170_000, "now_ms": 1_000 * version,
            "move_data": {"new_fen": f"fen-after-{version}", "new_pgn": f"pgn-{version}"}}


@pytest.fixture
def behind(pg, monkeypatch):
    """Copies run in the background, in sessions of the real database."""
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    monkeypatch.setattr(state_manager, "followups_inline", False)


async def test_a_copy_queued_behind_the_move_waits_for_the_finish_and_leaves_it(pg, behind):
    game_id = await _game(pg)
    async with pg() as finishing:
        row = (await finishing.execute(select(Game).where(Game.id == game_id).with_for_update())).scalar_one()
        row.result, row.termination = "1-0", "resignation"
        # The finish writes the Redis version after the last move: the same version the last move's copy carries,
        # so only the status check keeps the copy off the finished row.
        row.status, row.board_fen, row.pgn, row.state_version = GameStatus.COMPLETED, FINAL_FEN, FINAL_PGN, 40
        await finishing.flush()
        # The last move's copy: queuing returns at once, the copy itself is held back while the finish holds the row.
        await asyncio.wait_for(state_manager.queue_db_copy(game_id, _move(40)), timeout=BLOCKED_PROBE_S)
        await asyncio.sleep(BLOCKED_PROBE_S)
        assert game_id in state_manager._db_copy_latest or game_id in state_manager._db_copy_running
        await finishing.commit()
    await state_manager.settle_followups()
    async with pg() as db:
        row = await db.get(Game, game_id)
        assert (row.status, row.board_fen, row.pgn, row.state_version) == (GameStatus.COMPLETED, FINAL_FEN, FINAL_PGN, 40)


async def test_copies_queued_while_one_waits_end_with_the_newest(pg, behind):
    game_id = await _game(pg)
    async with pg() as holder:
        await holder.execute(select(Game).where(Game.id == game_id).with_for_update())
        await state_manager.queue_db_copy(game_id, _move(1))
        await asyncio.sleep(BLOCKED_PROBE_S)          # copy 1 is held back by the lock
        for version in (2, 4, 3):                      # 3 arrives after 4
            await state_manager.queue_db_copy(game_id, _move(version))
        await holder.rollback()
    await state_manager.settle_followups()
    async with pg() as db:
        row = await db.get(Game, game_id)
        assert (row.state_version, row.board_fen, row.pgn) == (4, "fen-after-4", "pgn-4")
    assert game_id not in state_manager._db_copy_running and game_id not in state_manager._db_copy_latest
