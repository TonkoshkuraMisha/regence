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


FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


async def _solver_and_puzzle(pg, name: str) -> tuple[int, int]:
    async with pg() as db:
        solver = User(username=name, hashed_password="pw")
        puzzle = Puzzle(source="test", source_id=name[:20], fen=FEN, moves="f1c4 g8f6 f3g5 d7d5", rating=1500)
        db.add_all([solver, puzzle])
        await db.commit()
        solver_id, puzzle_id = solver.id, puzzle.id
    await puzzles._save_session(str(solver_id), puzzles.PuzzleSession(puzzle_id=puzzle_id))
    return solver_id, puzzle_id


async def test_two_give_ups_at_once_credit_the_rating_once(pg, real_redis, monkeypatch):
    solver_id, puzzle_id = await _solver_and_puzzle(pg, "puz_racer")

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
    assert len(arrived) == 2                                   # the race really happened: both read the session
    async with pg() as db:
        assert (await db.get(User, solver_id)).puzzle_games == 1
        assert await db.scalar(select(func.count()).select_from(PuzzleAttempt)) == 1



async def test_a_hint_that_read_the_puzzle_before_a_give_up_does_not_bring_it_back(pg, real_redis, monkeypatch):
    """The review of #806: a late write of progress must not resurrect a finished puzzle for a second credit."""
    solver_id, puzzle_id = await _solver_and_puzzle(pg, "puz_hinter")
    real_active = puzzles._active
    read = asyncio.Event()
    finished = asyncio.Event()

    async def hint_waits_for_the_give_up(db, user, wanted):
        found = await real_active(db, user, wanted)
        read.set()
        await asyncio.wait_for(finished.wait(), 10)
        return found

    async def hint() -> str | None:
        async with pg() as db:
            try:
                await puzzles.hint(db, await db.get(User, solver_id), puzzle_id)
            except puzzles.PuzzleError as error:
                return error.code
        return None

    async def give_up_after_the_read() -> None:
        await read.wait()
        monkeypatch.setattr(puzzles, "_active", real_active)
        async with pg() as db:
            await puzzles.give_up(db, await db.get(User, solver_id), puzzle_id)
        finished.set()

    monkeypatch.setattr(puzzles, "_active", hint_waits_for_the_give_up)
    outcome, _ = await asyncio.gather(hint(), give_up_after_the_read())
    assert outcome == "puzzle_not_active"
    assert await real_redis.get(puzzles._session_key(str(solver_id))) is None
    async with pg() as db:
        assert (await db.get(User, solver_id)).puzzle_games == 1


async def test_a_failed_credit_gives_the_puzzle_back_as_it_was(pg, real_redis, monkeypatch):
    solver_id, puzzle_id = await _solver_and_puzzle(pg, "puz_unlucky")
    before = await real_redis.get(puzzles._session_key(str(solver_id)))

    async def broken(*args, **kwargs):
        raise RuntimeError("metrics down")

    monkeypatch.setattr(puzzles.product_metrics, "record_event", broken)
    async with pg() as db:
        with pytest.raises(RuntimeError):
            await puzzles.give_up(db, await db.get(User, solver_id), puzzle_id)
    assert await real_redis.get(puzzles._session_key(str(solver_id))) == before
    async with pg() as db:
        assert (await db.get(User, solver_id)).puzzle_games == 0
