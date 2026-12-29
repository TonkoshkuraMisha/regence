"""
A fair-play penalty is never lost (task 43.13, P2-10), on a real PostgreSQL: two games of one player evaluated at once
both read the same trust factor and wrote their own result - one penalty vanished. The evaluation now reads the player's
row under its lock (with_for_update(key_share=True) = FOR NO KEY UPDATE): the second waits for the first's commit and
subtracts from the lowered value. A gate holds the first evaluation's commit until the second has started, which makes the
overlap certain (the evaluation reads Redis before it locks anything - owner's review of 11.12.2026 - so the gate sits
at the commit, inside the locked window).

The same review: two games of the same two players with colours swapped, both players penalised in both, used to lock
white then black - A then B in one, B then A in the other - a deadlock that lost a penalty. Rows are now locked in the
order of their ids.
"""

import asyncio
import os

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.game import Game, GameStatus
from src.models.move import Move
from src.models.user import User
from src.services import anticheat

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

PENALTY = 10
OVERLAP_S = 0.3


async def _evaluate_overlapping(pg, game_ids: list[int], monkeypatch) -> None:
    """Evaluates the games at once: the first one's commit waits until the second has started and had time to lock."""
    second_started = asyncio.Event()
    real_commit = AsyncSession.commit
    held: list[int] = []

    async def gated_commit(self):
        if not held:
            held.append(1)
            try:
                await asyncio.wait_for(second_started.wait(), 1.0)
            except TimeoutError:
                pass
            await asyncio.sleep(OVERLAP_S)            # the second, if not blocked by the lock, reads the old value
        await real_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", gated_commit)

    async def evaluate(game_id: int, delay: float) -> None:
        await asyncio.sleep(delay)
        if delay:
            second_started.set()
        async with pg() as db:
            await anticheat.evaluate_game_telemetry(db, game_id)

    await asyncio.gather(evaluate(game_ids[0], 0), evaluate(game_ids[1], 0.1))


async def _users(pg, *names: str) -> list[int]:
    async with pg() as db:
        users = [User(username=name, hashed_password="pw") for name in names]
        db.add_all(users)
        await db.commit()
        return [u.id for u in users]


async def _games(pg, pairs: list[tuple[int, int]], moves_by: list[int]) -> list[int]:
    async with pg() as db:
        games = [Game(white_player_id=w, black_player_id=b, status=GameStatus.COMPLETED, result="1-0") for w, b in pairs]
        db.add_all(games)
        await db.flush()
        for game in games:
            for number, player_id in enumerate(moves_by, 1):
                db.add(Move(game_id=game.id, player_id=player_id, move_number=number, notation="e2e4",
                            time_taken_ms=1000))
        await db.commit()
        return [g.id for g in games]


async def test_two_games_evaluated_at_once_lose_no_penalty(pg, real_redis, monkeypatch):
    player_id, other_id = await _users(pg, "ac_player", "ac_other")
    game_ids = await _games(pg, [(player_id, other_id)] * 2, [player_id])

    def penalised(moves):
        return {"penalty": PENALTY if moves and moves[0].player_id == player_id else 0, "blur_ratio": 0.0,
                "timing_cv": 0.0}

    monkeypatch.setattr(anticheat, "compute_telemetry_penalty", penalised)
    await _evaluate_overlapping(pg, game_ids, monkeypatch)
    async with pg() as db:
        assert (await db.get(User, player_id)).trust_factor == 100 - 2 * PENALTY


async def test_swapped_colours_evaluated_at_once_neither_deadlock_nor_lose_a_penalty(pg, real_redis, monkeypatch):
    """
    The gate sits between a session's first and second row lock (independent review of #853: a gate at the commit let
    the first evaluation hold both rows before the second began, so the old colour order passed too). Each evaluation,
    after its first lock, waits until the other has tried its own first lock: in colour order they would hold A and B
    and then each wait for the other - PostgreSQL's deadlock detector would abort one. In id order the second waits on
    the first's first row, holding nothing.
    """
    a_id, b_id = await _users(pg, "ac_a", "ac_b")
    game_ids = await _games(pg, [(a_id, b_id), (b_id, a_id)], [a_id, b_id])

    def penalised(moves):
        return {"penalty": PENALTY if moves else 0, "blur_ratio": 0.0, "timing_cv": 0.0}

    monkeypatch.setattr(anticheat, "compute_telemetry_penalty", penalised)
    real_execute = AsyncSession.execute
    order: dict[int, int] = {}                 # session -> 0 or 1, in the order of their first lock attempt
    tried = [asyncio.Event(), asyncio.Event()]

    async def gated_execute(self, statement, *args, **kwargs):
        if getattr(statement, "_for_update_arg", None) is None:
            return await real_execute(self, statement, *args, **kwargs)
        first = id(self) not in order
        index = order.setdefault(id(self), len(order))
        if first:
            tried[index].set()
        result = await real_execute(self, statement, *args, **kwargs)
        if first and index < 2:
            try:
                await asyncio.wait_for(tried[1 - index].wait(), 1.0)
            except TimeoutError:
                pass
            await asyncio.sleep(OVERLAP_S)
        return result

    monkeypatch.setattr(AsyncSession, "execute", gated_execute)

    async def evaluate(game_id: int) -> None:
        async with pg() as db:
            await anticheat.evaluate_game_telemetry(db, game_id)

    await asyncio.gather(*(evaluate(game_id) for game_id in game_ids))      # a deadlock would raise here
    async with pg() as db:
        for user_id in (a_id, b_id):
            assert (await db.get(User, user_id)).trust_factor == 100 - 2 * PENALTY


async def test_a_game_is_evaluated_once_under_parallel_finishes(pg, real_redis):
    """Task 39.212 d (the Redis SET NX it replaces had the same test): eight evaluations of one game at once, each in its
    own transaction - the mark is a conditional UPDATE of the game's row, so exactly one claims it and the rest wait for
    its commit and find it."""
    from datetime import UTC, datetime

    player_id, other_id = await _users(pg, "ac_once", "ac_once_other")
    (game_id,) = await _games(pg, [(player_id, other_id)], [player_id])

    async def claim() -> bool:
        async with pg() as db:
            claimed = await anticheat._claim_evaluation(db, game_id, datetime.now(UTC))
            await asyncio.sleep(0.05)                 # hold the row a moment: the others queue on it
            await db.commit()
            return claimed

    claims = await asyncio.gather(*(claim() for _ in range(8)))
    assert sorted(claims) == [False] * 7 + [True]


async def test_the_retry_sweep_and_the_follow_up_at_once_penalise_once(pg, real_redis, monkeypatch):
    """Task 39.230: the hourly sweep and the game's own follow-up may reach one unmarked game at the same moment (a
    follow-up that runs late). The mark is a conditional UPDATE of the game's row, so one of them claims it and the other,
    blocked on the row until the first commits, finds it: the player loses one penalty, not two. The first commit is held
    so the two certainly overlap. The game is created by the ORM as the real path does: its summary is SQL NULL, which the
    sweep's query must see on PostgreSQL."""
    from datetime import UTC, datetime, timedelta

    player_id, other_id = await _users(pg, "ac_sweep", "ac_sweep_other")
    (game_id,) = await _games(pg, [(player_id, other_id)], [player_id])
    now = datetime.now(UTC)
    async with pg() as db:
        (await db.get(Game, game_id)).finished_at = now - timedelta(hours=1)
        await db.commit()

    def penalised(moves):
        return {"penalty": PENALTY if moves and moves[0].player_id == player_id else 0, "blur_ratio": 0.0,
                "timing_cv": 0.0}

    monkeypatch.setattr(anticheat, "compute_telemetry_penalty", penalised)
    real_commit = AsyncSession.commit
    held: list[int] = []

    async def gated_commit(self):
        if not held:
            held.append(1)
            await asyncio.sleep(OVERLAP_S)            # the other evaluation runs meanwhile and blocks on the row
        await real_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", gated_commit)

    async def sweep() -> tuple[int, int]:
        async with pg() as db:
            return await anticheat.evaluate_missed(db, now=now)

    async def follow_up() -> None:
        async with pg() as db:
            await anticheat.evaluate_game_telemetry(db, game_id)

    swept, _ = await asyncio.gather(sweep(), follow_up())
    assert swept == (1, 0)
    async with pg() as db:
        assert (await db.get(User, player_id)).trust_factor == 100 - PENALTY
        assert (await db.get(Game, game_id)).telemetry_evaluated_at is not None
        assert await anticheat.evaluate_missed(db, now=now) == (0, 0)


async def test_a_failed_read_in_one_game_does_not_fail_the_rest_of_the_sweep(pg, real_redis, monkeypatch):
    """Review of #1833: a statement that fails before the evaluation's own try (the game's or its moves' read) leaves the
    PostgreSQL transaction aborted, and every later game of the batch failed on the same session. The sweep now rolls
    back after a failure: the next game is evaluated, the failed one stays unmarked for the next run."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import text

    player_id, other_id = await _users(pg, "ac_poison", "ac_poison_other")
    broken_id, good_id = await _games(pg, [(player_id, other_id)] * 2, [player_id])
    now = datetime.now(UTC)
    async with pg() as db:
        (await db.get(Game, broken_id)).finished_at = now - timedelta(hours=1)   # newest: the sweep takes it first
        (await db.get(Game, good_id)).finished_at = now - timedelta(hours=2)
        await db.commit()

    def penalised(moves):
        return {"penalty": PENALTY if moves and moves[0].player_id == player_id else 0, "blur_ratio": 0.0,
                "timing_cv": 0.0}

    monkeypatch.setattr(anticheat, "compute_telemetry_penalty", penalised)
    real = anticheat.evaluate_game_telemetry

    async def reads_fail_for_the_broken_game(db, game_id, force=False):
        if game_id == broken_id:
            await db.execute(text("SELECT 1 / 0"))      # a failed statement: the transaction is now aborted
        return await real(db, game_id, force)

    monkeypatch.setattr(anticheat, "evaluate_game_telemetry", reads_fail_for_the_broken_game)
    async with pg() as db:
        assert await anticheat.evaluate_missed(db, now=now) == (1, 1)
    async with pg() as db:
        assert (await db.get(User, player_id)).trust_factor == 100 - PENALTY
        assert (await db.get(Game, broken_id)).telemetry_evaluated_at is None
        assert (await db.get(Game, good_id)).telemetry_evaluated_at is not None
