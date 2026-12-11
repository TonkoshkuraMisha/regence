"""
A fair-play penalty is never lost (task 43.13, P2-10), on a real PostgreSQL: two games of one player evaluated at once
both read the same trust factor and wrote their own result - one penalty vanished. The evaluation now reads the player's
row under its lock: the second waits for the first's commit and subtracts from the lowered value. A gate in the first
evaluation, after its penalty and before its commit, makes the overlap certain.
"""

import asyncio
import os

import pytest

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


async def test_two_games_evaluated_at_once_lose_no_penalty(pg, real_redis, monkeypatch):
    async with pg() as db:
        player, other = User(username="ac_player", hashed_password="pw"), User(username="ac_other", hashed_password="pw")
        db.add_all([player, other])
        await db.flush()
        games = [Game(white_player_id=player.id, black_player_id=other.id, status=GameStatus.COMPLETED, result="1-0")
                 for _ in range(2)]
        db.add_all(games)
        await db.flush()
        for game in games:
            db.add(Move(game_id=game.id, player_id=player.id, move_number=1, notation="e2e4", time_taken_ms=1000))
        await db.commit()
        player_id, game_ids = player.id, [g.id for g in games]

    def penalised(moves):
        return {"penalty": PENALTY if moves and moves[0].player_id == player_id else 0, "blur_ratio": 0.0,
                "timing_cv": 0.0}

    monkeypatch.setattr(anticheat, "compute_telemetry_penalty", penalised)
    second_started = asyncio.Event()
    held = []

    async def gated(game_id, user_id):
        if user_id == player_id and not held:       # the first evaluation waits here, its penalty not yet committed
            held.append(game_id)
            try:
                await asyncio.wait_for(second_started.wait(), 1.0)
            except TimeoutError:
                pass
            await asyncio.sleep(0.3)                 # the second, if not blocked, reads the old value meanwhile
        return {}

    import src.api.fair_play as fair_play
    monkeypatch.setattr(fair_play, "engine_requesters_during_game", gated)

    async def evaluate(game_id: int, delay: float) -> None:
        await asyncio.sleep(delay)
        if delay:
            second_started.set()
        async with pg() as db:
            await anticheat.evaluate_game_telemetry(db, game_id)

    await asyncio.gather(evaluate(game_ids[0], 0), evaluate(game_ids[1], 0.1))
    async with pg() as db:
        assert (await db.get(User, player_id)).trust_factor == 100 - 2 * PENALTY
