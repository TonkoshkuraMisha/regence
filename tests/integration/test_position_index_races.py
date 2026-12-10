"""
One game laid out into the position index twice at once, on a real PostgreSQL (task 45.20, F-1): the analysis task
and the hourly sweep - or a repeated analysis task - may index the same game together. index_by_id locks the game row
(FOR NO KEY UPDATE) and reads it fresh, so the second waits and adds nothing; without the lock both read
positions_indexed = false and every move of the game was counted twice. A gate after the read makes the overlap certain.
"""

import asyncio
import os

import chess
import pytest

from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import position_index

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


async def test_two_indexers_of_one_game_count_it_once(pg, monkeypatch):
    async with pg() as db:
        white, black = User(username="idx_white", hashed_password="pw"), User(username="idx_black", hashed_password="pw")
        db.add_all([white, black])
        await db.flush()
        game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, result="1-0",
                    pgn='[Result "1-0"]\n\n1. e4 e5 1-0\n')
        db.add(game)
        await db.commit()
        game_id = game.id

    arrived: list[int] = []
    both = asyncio.Event()
    real_index_game = position_index.index_game

    async def gated(db, game):
        # Past the read of positions_indexed, each indexer waits for the other: without the lock both saw "false".
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return await real_index_game(db, game)

    monkeypatch.setattr(position_index, "index_game", gated)

    async def one() -> bool:
        async with pg() as db:
            return await position_index.index_by_id(db, game_id)

    assert sorted(await asyncio.gather(one(), one())) == [False, True]
    async with pg() as db:
        [e4] = [s for s in await position_index.moves_from(db, chess.Board()) if s.move_uci == "e2e4"]
        assert e4.games == 1
