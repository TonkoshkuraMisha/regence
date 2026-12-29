"""
The engine match of a game evaluated twice at once (task 58.1) on a real PostgreSQL: two runs of
engine_match.evaluate_game for the same reviewed game - a retried analysis task and a second worker - store one result
and open one review request. Both runs read the game unevaluated before either writes (a gate holds the first at the
telemetry read until the second has reached it), so only the conditional update (WHERE engine_match IS NULL) keeps the
second from reporting again. SQLite does not run the two sessions at once, so only this test proves it.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.user import User
from src.services import engine_match
from src.services.analysis_service import REVIEW_DEPTH
from tests.engine_match_games import made_up_game

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


async def test_two_runs_at_once_store_one_result_and_open_one_review(pg, monkeypatch):
    pgn, moves = made_up_game()
    async with pg() as db:
        white, black = User(username="race_white", hashed_password="pw"), User(username="race_black", hashed_password="pw")
        db.add_all([white, black])
        await db.commit()
        game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, is_rated=True,
                    result="1-0", pgn=pgn)
        db.add(game)
        await db.commit()
        game_id = game.id

    arrived: set[asyncio.Task] = set()
    both = asyncio.Event()
    original = engine_match._thinking_times

    async def gated(db, game):
        arrived.add(asyncio.current_task())
        if len(arrived) == 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return await original(db, game)

    monkeypatch.setattr(engine_match, "_thinking_times", gated)

    async def run():
        async with pg() as db:
            return await engine_match.evaluate_game(db, game_id, {"depth": REVIEW_DEPTH, "moves": moves})

    results = await asyncio.gather(run(), run())
    assert both.is_set(), "both runs read the game unevaluated"
    # The line that proves the claim: the report count below would hold anyway (one open review per player).
    assert sum(result is not None for result in results) == 1
    async with pg() as db:
        assert (await db.execute(select(func.count()).select_from(Report)
                                 .where(Report.kind == "cheat_review", Report.game_id == game_id))).scalar_one() == 1
        stored = (await db.execute(select(Game.engine_match).where(Game.id == game_id))).scalar_one()
        assert stored == next(result for result in results if result is not None)
