"""
A puzzle's result is credited once (task 43.4, cold review 08.12, R-04), on a real Redis and PostgreSQL: play and give_up
read the active puzzle, _finish committed the rating, and only then was the session deleted - two requests at once (a
double click on "Show solution", a move racing give-up) both credited the rating and both wrote an attempt. The session
is claimed (compare and delete) before anything is credited now; the loser is told the puzzle is no longer active.

A gate after the session is read holds the first call until the second has read it too, so the race is certain.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.models.puzzle import Puzzle, PuzzleAttempt
from src.models.user import User
from src.services import puzzles

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

GATE_S = 1.0


async def test_two_give_ups_at_once_credit_the_rating_once(pg, real_redis, monkeypatch):
    async with pg() as db:
        solver = User(username="puz_racer", hashed_password="pw")
        puzzle = Puzzle(source="test", source_id="r1", fen="r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
                        moves="f1c4 g8f6 f3g5 d7d5", rating=1500)
        db.add_all([solver, puzzle])
        await db.commit()
        solver_id, puzzle_id = solver.id, puzzle.id
    await puzzles._save_session(str(solver_id), puzzles.PuzzleSession(puzzle_id=puzzle_id))

    arrived: list[int] = []
    both = asyncio.Event()
    real_active = puzzles._active

    async def read_then_gated(db, user, wanted):
        found = await real_active(db, user, wanted)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(puzzles, "_active", read_then_gated)

    async def give_up() -> str | None:
        async with pg() as db:
            try:
                await puzzles.give_up(db, await db.get(User, solver_id), puzzle_id)
            except puzzles.PuzzleError as error:
                return error.code
        return None

    assert sorted(await asyncio.gather(give_up(), give_up()), key=str) == [None, "puzzle_not_active"]
    async with pg() as db:
        assert (await db.get(User, solver_id)).puzzle_games == 1
        assert await db.scalar(select(func.count()).select_from(PuzzleAttempt)) == 1
