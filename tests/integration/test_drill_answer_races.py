"""
A personal puzzle's answer is credited once (task 43.4, the class of R-04), on a real PostgreSQL and Redis: two answers
at once (a double click) both read the row and both moved the streak - one solve could "master" the puzzle. The first
answer claims the puzzle (SET NX) and reads the row under its lock; the second is told the puzzle is no longer active.
"""

import asyncio
import os

import pytest

from src.models.game import Game, GameStatus
from src.models.puzzle import PersonalPuzzle
from src.models.user import User
from src.services import personal_puzzles
from src.services.puzzles import PuzzleError

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

FEN = "rnbqkb1r/pppp1ppp/5n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 3"


async def test_two_answers_at_once_move_the_streak_once(pg, real_redis):
    async with pg() as db:
        solver = User(username="pp_racer", hashed_password="pw")
        opponent = User(username="pp_opponent", hashed_password="pw")
        db.add_all([solver, opponent])
        await db.flush()
        game = Game(white_player_id=opponent.id, black_player_id=solver.id, status=GameStatus.COMPLETED, result="1-0")
        db.add(game)
        await db.flush()
        puzzle = PersonalPuzzle(user_id=solver.id, game_id=game.id, ply=6, fen=FEN, solution="g7g6", played="g8f6",
                                cp_loss=500, themes="")
        db.add(puzzle)
        await db.commit()
        solver_id, puzzle_id = solver.id, puzzle.id

    async def answer() -> str:
        async with pg() as db:
            user = await db.get(User, solver_id)
            try:
                await personal_puzzles.answer(db, user, puzzle_id, "g7g6")
                return "credited"
            except PuzzleError as refused:
                return refused.code

    results = await asyncio.gather(answer(), answer())
    assert sorted(results) == ["credited", "puzzle_not_active"]
    async with pg() as db:
        stored = await db.get(PersonalPuzzle, puzzle_id)
        assert (stored.solved_streak, stored.attempts) == (1, 1)
