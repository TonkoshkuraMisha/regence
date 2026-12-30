"""
The engine match of a game evaluated twice at once (task 58.1) on a real PostgreSQL: two runs of
engine_match.evaluate_game for the same reviewed game - a retried analysis task and a second worker - store one result
and open one review request. Both runs read the game unevaluated before either writes (a gate holds the first at the
telemetry read until the second has reached it), so only the conditional update (WHERE engine_match IS NULL) keeps the
second from reporting again. SQLite does not run the two sessions at once, so only this test proves it.

The hourly sweep (engine_match.evaluate_missed, step 2) meets the same game as a late review: the two store one result
and open one review. And a failed statement in one game of the sweep (the PostgreSQL transaction aborted) does not fail
the games after it: the sweep rolls back after each game. Only a real PostgreSQL aborts a transaction on a failed
statement, so only these tests prove it.
"""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update

from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.user import User
from src.services import engine_match
from src.services.analysis_service import ANALYSIS_FORMAT_VERSION, REVIEW_DEPTH
from tests.engine_match_games import made_up_game

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


async def _reviewed_game(pg, name: str, finished_at: datetime) -> tuple[int, int, list[dict]]:
    """A rated game of two people as the background review leaves it: its review stored, no engine match yet.
    Returns (game id, White's id, the review moves)."""
    pgn, moves = made_up_game()
    async with pg() as db:
        white = User(username=f"{name}_white", hashed_password="pw")
        black = User(username=f"{name}_black", hashed_password="pw")
        db.add_all([white, black])
        await db.commit()
        game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, is_rated=True,
                    result="1-0", pgn=pgn, finished_at=finished_at,
                    analysis_json=json.dumps({"depth": REVIEW_DEPTH, "moves": moves,
                                              "format_version": ANALYSIS_FORMAT_VERSION, "engine": "Stockfish"}))
        db.add(game)
        await db.commit()
        return game.id, white.id, moves


async def _cheat_reviews(pg, game_ids: list[int]) -> list[tuple[int, int]]:
    """The open review requests of these games as (game id, reported player id)."""
    async with pg() as db:
        return [tuple(row) for row in (await db.execute(
            select(Report.game_id, Report.target_id)
            .where(Report.kind == "cheat_review", Report.game_id.in_(game_ids)))).all()]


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


async def test_the_sweep_and_a_late_review_at_once_store_one_result_and_open_one_review(pg, monkeypatch):
    """Step 2: the hourly sweep picks a game whose review is stored, while the game's own late review evaluates it. Both
    read it unevaluated (the same gate as above holds the first at the telemetry read until the second reaches it); the
    conditional update lets one store and report, the other sees it taken: one result, one review request."""
    now = datetime.now(UTC)
    game_id, white_id, moves = await _reviewed_game(pg, "sweep_race", now - timedelta(hours=2))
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

    async def sweep():
        async with pg() as db:
            return await engine_match.evaluate_missed(db, now=now)

    async def late_review():
        async with pg() as db:
            return await engine_match.evaluate_game(db, game_id, {"depth": REVIEW_DEPTH, "moves": moves})

    (evaluated, failed, skipped), direct = await asyncio.gather(sweep(), late_review())
    assert both.is_set(), "the sweep and the review read the game unevaluated"
    assert failed == 0 and evaluated + skipped == 1
    assert evaluated + (direct is not None) == 1          # the line that proves the claim: one of them stored it
    assert await _cheat_reviews(pg, [game_id]) == [(game_id, white_id)]
    async with pg() as db:
        assert (await db.execute(select(Game.engine_match).where(Game.id == game_id))).scalar_one() is not None
        assert await engine_match.evaluate_missed(db, now=now) == (0, 0, 0)   # evaluated: not picked again


async def test_a_failed_read_in_one_game_does_not_fail_the_rest_of_the_sweep(pg, monkeypatch):
    """Step 2 review: a statement that fails in one game (here before its evaluation) leaves the PostgreSQL transaction
    aborted; without the rollback after each game every later game of the batch would fail on the same session. The
    newest game breaks, so the sweep meets it first: it is counted failed and stays unevaluated for the next run, the
    other is evaluated and its matching side reported."""
    now = datetime.now(UTC)
    broken_id, _, _ = await _reviewed_game(pg, "poison_broken", now - timedelta(hours=1))
    good_id, good_white_id, _ = await _reviewed_game(pg, "poison_good", now - timedelta(hours=2))
    real = engine_match.evaluate_game

    async def reads_fail_for_the_broken_game(db, game_id, report):
        if game_id == broken_id:
            await db.execute(text("SELECT 1 / 0"))      # a failed statement: the transaction is now aborted
        return await real(db, game_id, report)

    monkeypatch.setattr(engine_match, "evaluate_game", reads_fail_for_the_broken_game)
    async with pg() as db:
        assert await engine_match.evaluate_missed(db, now=now) == (1, 1, 0)
    async with pg() as db:
        stored = dict((await db.execute(select(Game.id, Game.engine_match)
                                        .where(Game.id.in_([broken_id, good_id])))).all())
    assert stored[broken_id] is None and stored[good_id] is not None
    assert await _cheat_reviews(pg, [broken_id, good_id]) == [(good_id, good_white_id)]


async def test_the_unreviewed_count_runs_on_postgresql(pg):
    """Step 3: the count /metrics reads (regence_engine_match_unreviewed_games) on the real database - a game whose review
    was stored is the sweep's, one whose review never came is counted."""
    now = datetime.now(UTC)
    reviewed_id, _, _ = await _reviewed_game(pg, "counted_seen", now - timedelta(days=1))
    missed_id, _, _ = await _reviewed_game(pg, "counted_miss", now - timedelta(days=1))
    async with pg() as db:
        await db.execute(update(Game).where(Game.id == missed_id).values(analysis_json=None))
        await db.commit()
        assert await engine_match.count_unreviewed(db, now=now) == 1
