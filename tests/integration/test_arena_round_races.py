# --- FILE: tests/integration/test_arena_round_races.py ---
"""
Task 42.2 on a real PostgreSQL and Redis: a Swiss round is decided in one transaction under the arena lock. Before, every
pair committed on its own (matchmaker._create_game_record on the shared session): the lock was gone after the first
pair while its arena row did not exist yet, so a parallel advance opened the next round; and a later pair's failure rolled
back the first pair's arena row while its game was already being played. And (owner's review of 11.12.2026) a drain that
starts while a round is paired defers the whole round, instead of scoring the remaining pairs as draws without play.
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
    # The busy pair is scored without play (owner decision 15.12.2026, P2-13: the busy player forfeits), the other plays.
    assert (current, per_round) == (1, {1: 2})
    async with pg() as db:
        played = (await db.execute(select(ArenaGame).where(ArenaGame.arena_id == arena_id))).scalars().all()
        live = [g for g in played if g.result is None]
        assert len(live) == 1
        assert (await db.get(Game, live[0].game_id)).status == GameStatus.IN_PROGRESS
        assert await real_redis.exists(f"game:{live[0].game_id}:state")      # it went live after the commit
        slots = {row.user_id: row.game_id for row in (await db.execute(select(ActiveGamePlayer))).scalars()}
        assert slots[live[0].white_id] == slots[live[0].black_id] == live[0].game_id   # its live slots survived
        unplayed = next(g for g in played if g.result is not None)
        scores = {p.user_id: p.score for p in (await db.execute(
            select(ArenaPlayer).where(ArenaPlayer.arena_id == arena_id))).scalars()}
        free = unplayed.black_id if unplayed.white_id == users[0] else unplayed.white_id
        assert users[0] in (unplayed.white_id, unplayed.black_id)             # the busy player's pair is the unplayed one
        assert scores[users[0]] == 0 and scores[free] == arena_service.points(1.0, 0)   # forfeit: a point to the free one


async def test_a_game_that_cannot_go_live_is_committed_and_recovered(pg, real_redis, monkeypatch):
    # Review of 42.2: the round is committed before any game goes live; a game whose launch fails (Redis gone at that
    # moment) keeps its rows and live slots, the others go live, and the reconciliation gives it its state.
    from src.services.game_state import state_manager
    from src.services.matchmaker import matchmaker

    arena_id, _ = await _swiss(pg, 4)
    real_launch = matchmaker.launch_prepared_game
    failed: list[int] = []

    async def flaky(created, manager, arena):
        if not failed:
            failed.append(int(created["game_id"]))
            raise ConnectionError("Redis is unreachable")
        return await real_launch(created, manager, arena)

    monkeypatch.setattr(matchmaker, "launch_prepared_game", flaky)
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    await _advance(pg, arena_id)

    current, per_round = await _round_of(pg, arena_id)
    assert (current, per_round) == (1, {1: 2})
    async with pg() as db:
        games = (await db.execute(select(ArenaGame).where(ArenaGame.arena_id == arena_id))).scalars().all()
        for g in games:
            assert (await db.get(Game, g.game_id)).status == GameStatus.IN_PROGRESS
    launched = [g.game_id for g in games if g.game_id not in failed]
    assert await real_redis.exists(f"game:{launched[0]}:state") and not await real_redis.exists(f"game:{failed[0]}:state")

    for _ in range(2):                                       # an orphan is recovered on its second sighting
        await state_manager.reconcile_unfinished_games()
    assert await real_redis.exists(f"game:{failed[0]}:state")


async def test_a_drain_during_the_pairing_defers_the_round_not_draws_it(pg, real_redis, monkeypatch):
    """
    The drain begins after advance_swiss's own check, while the pairs start (the second pair meets server_draining):
    the round is not opened at all - no number, no bye point, no game, no live slot, no Redis state - and the next
    advance after the restart opens it whole.
    """
    from src.services import drain
    from src.services.matchmaker import MatchmakingError

    arena_id, _ = await _swiss(pg, 7)                    # odd: the round also gives a bye, which must be undone too
    calls = []
    restarted = drain.ensure_accepting_games

    async def draining_from_the_second_pair() -> None:
        calls.append(1)
        if len(calls) >= 2:
            raise MatchmakingError("server_draining")

    monkeypatch.setattr(drain, "ensure_accepting_games", draining_from_the_second_pair)
    await _advance(pg, arena_id)

    assert len(calls) == 2
    assert await _round_of(pg, arena_id) == (0, {})
    async with pg() as db:
        assert (await db.execute(select(func.count()).select_from(Game))).scalar_one() == 0
        assert (await db.execute(select(func.count()).select_from(ActiveGamePlayer))).scalar_one() == 0
        players = (await db.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == arena_id))).scalars().all()
        assert all(p.score == 0 and p.games == 0 and p.byes == 0 for p in players)
    assert not await real_redis.keys("game:*:state")

    monkeypatch.setattr(drain, "ensure_accepting_games", restarted)   # the restart is over
    await _advance(pg, arena_id)
    assert await _round_of(pg, arena_id) == (1, {1: 3})
