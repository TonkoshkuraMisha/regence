# --- FILE: tests/integration/test_league_standing_cache.py ---
"""
The team league's cached standing (TD-36) on a real PostgreSQL and Redis. The in-memory test double ignores expiries and
proves no ordering, so these two tests use the real ones:
- a reader that read the league's version before a game between two teams was committed and the version raised stores
  its standing under the old version, and the next reader computes the standing again and sees the game;
- a cached standing expires after STANDING_TTL_S (shortened to one second here), so a lost raise is served only until
  then.
"""

import asyncio
import os
from datetime import UTC, datetime

import pytest

from src.models.game import Game, GameStatus
from src.models.team import Team, TeamMember
from src.models.user import User
from src.services import league

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")),
                       reason="TEST_DATABASE_URL and TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

# How long a test waits for a step of the other task before it fails, seconds.
STEP_S = 5


async def _two_teams(pg) -> tuple[int, int]:
    """Two players, each in a team of their own; their ids."""
    async with pg() as db:
        kings, pawns = User(username="kings", hashed_password="x"), User(username="pawns", hashed_password="x")
        db.add_all([kings, pawns])
        await db.flush()
        for player, name in ((kings, "Kings of Rook"), (pawns, "Pawn Storm")):
            team = Team(name=name, owner_id=player.id)
            db.add(team)
            await db.flush()
            db.add(TeamMember(team_id=team.id, user_id=player.id))
        await db.commit()
        return kings.id, pawns.id


async def _record_win(pg, winner: int, loser: int) -> None:
    """A rated game the winner won, committed this season."""
    async with pg() as db:
        db.add(Game(white_player_id=winner, black_player_id=loser, status=GameStatus.COMPLETED, is_rated=True,
                    result="1-0", white_initial_rating=1500, black_initial_rating=1500, finished_at=datetime.now(UTC)))
        await db.commit()


async def _read(pg) -> tuple[str, dict[int, int], dict[int, int]]:
    async with pg() as db:
        return await league.cached_season_points(db)


async def test_a_reader_that_computed_before_a_raise_never_hides_it(pg, real_redis, monkeypatch):
    kings, pawns = await _two_teams(pg)
    computations: list[dict[int, int]] = []
    held, release = asyncio.Event(), asyncio.Event()
    real = league.season_points

    async def held_first(db, season=None):
        result = await real(db, season)
        computations.append(result[1])
        if not held.is_set():               # only the first reader is held, with the points it computed
            held.set()
            await release.wait()
        return result

    monkeypatch.setattr(league, "season_points", held_first)
    slow_reader = asyncio.create_task(_read(pg))
    await asyncio.wait_for(held.wait(), STEP_S)     # it read the version and computed a season without games
    await _record_win(pg, kings, pawns)             # the game is committed ...
    await league.standing_changed()                 # ... and the version raised after it, as game_state._after_finish does
    release.set()
    assert (await asyncio.wait_for(slow_reader, STEP_S))[1] == {}   # it answered what it computed and stored that

    _, teams, players = await _read(pg)             # under the old version, which the next reader does not accept
    assert players == {kings: 2} and sum(teams.values()) == 2
    assert (await _read(pg))[1] == teams and len(computations) == 2  # that one is cached now: no third computation


async def test_a_cached_standing_expires_after_its_lifetime(pg, real_redis, monkeypatch):
    monkeypatch.setattr(league, "STANDING_TTL_S", 1)
    kings, pawns = await _two_teams(pg)
    key, teams, _ = await _read(pg)
    assert teams == {}
    cache_key = league.STANDING_KEY.format(season=key)
    assert 0 < await real_redis.ttl(cache_key) <= 1
    await _record_win(pg, kings, pawns)             # a raise that was lost: nothing tells the cache about the game
    assert (await _read(pg))[1] == {}               # within its lifetime the old standing is served
    await asyncio.sleep(1.2)
    assert await real_redis.exists(cache_key) == 0
    assert sum((await _read(pg))[1].values()) == 2  # past it, the standing is computed again
