# --- FILE: tests/integration/test_arena_round_races.py ---
"""
Task 42.2 on a real PostgreSQL and Redis: a Swiss round is decided in one transaction under the arena lock. Before, every
pair committed on its own (matchmaker._create_game_record on the shared session): the lock was gone after the first
pair while its arena row did not exist yet, so a parallel advance opened the next round; and a later pair's failure rolled
back the first pair's arena row while its game was already being played.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.models.active_game import ActiveGamePlayer
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import arena as arena_service

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def _swiss(pg, players: int) -> tuple[int, list[int]]:
    """A Swiss arena that started a minute ago, 3 rounds, with its players and no games yet."""
    now = datetime.now(UTC)
    async with pg() as db:
        users = [User(username=f"round_{i}", hashed_password="pw") for i in range(players)]
        arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=1),
                      ends_at=now + timedelta(hours=2), format="swiss", rounds=3)
        db.add_all([*users, arena])
        await db.flush()
        db.add_all([ArenaPlayer(arena_id=arena.id, user_id=u.id, rating=1500 + i) for i, u in enumerate(users)])
        await db.commit()
        return arena.id, [u.id for u in users]


async def _advance(pg, arena_id: int) -> None:
    async with pg() as db:
        await arena_service.advance_swiss(db, await db.get(Arena, arena_id))
        await db.commit()


async def _round_of(pg, arena_id: int) -> tuple[int, dict[int, int]]:
    """The arena's current round and how many arena games each round has."""
    async with pg() as db:
        current = (await db.get(Arena, arena_id)).current_round
        rows = (await db.execute(select(ArenaGame.round, func.count()).where(ArenaGame.arena_id == arena_id)
                                 .group_by(ArenaGame.round))).all()
        return current, {r: n for r, n in rows}


async def test_two_advances_at_once_open_one_round(pg, real_redis):
    arena_id, _ = await _swiss(pg, 6)

    await asyncio.gather(_advance(pg, arena_id), _advance(pg, arena_id))

    current, per_round = await _round_of(pg, arena_id)
    assert (current, per_round) == (1, {1: 3})            # one round, all three of its games - not round 2 as well


async def test_a_pair_that_cannot_start_leaves_the_rest_of_the_round(pg, real_redis):
    arena_id, users = await _swiss(pg, 4)
    async with pg() as db:                                   # one player is busy with another live game
        other = Game(white_player_id=users[0], black_player_id=users[1], status=GameStatus.IN_PROGRESS)
        db.add(other)
        await db.flush()
        db.add(ActiveGamePlayer(user_id=users[0], game_id=other.id))
        await db.commit()

    await _advance(pg, arena_id)

    current, per_round = await _round_of(pg, arena_id)
    assert (current, per_round) == (1, {1: 2})               # the busy pair is a draw without play, the other plays
    async with pg() as db:
        played = (await db.execute(select(ArenaGame).where(ArenaGame.arena_id == arena_id))).scalars().all()
        live = [g for g in played if g.result is None]
        assert len(live) == 1
        assert (await db.get(Game, live[0].game_id)).status == GameStatus.IN_PROGRESS
        assert await real_redis.exists(f"game:{live[0].game_id}:state")      # it went live after the commit
