"""
Arena "Play" at the same moment, on a real PostgreSQL and Redis (task 42.23, part 3: arena formats x parallel calls).
Pairing reads the waiting list and starts a game; two presses at once must still give every player at most one live
game, and nobody may be left both playing and waiting (the next press of a third player would pair them with a busy
player). SQLite and the in-memory Redis do not enforce the live-slot key and the reservations, so only these tests
prove it. (The other parallel calls of the matrix are proved elsewhere: two round advances -
test_arena_round_races.py, two joins - test_arena_join_races.py.)
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import arena as arena_service

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def _arena(pg, players: int) -> tuple[int, list[int]]:
    now = datetime.now(UTC)
    async with pg() as db:
        users = [User(username=f"ready_{i}", hashed_password="pw") for i in range(players)]
        arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                      ends_at=now + timedelta(hours=1))
        db.add_all([*users, arena])
        await db.flush()
        db.add_all([ArenaPlayer(arena_id=arena.id, user_id=u.id, rating=1500 + i) for i, u in enumerate(users)])
        await db.commit()
        return arena.id, [u.id for u in users]


async def _ready(pg, arena_id: int, user_id: int) -> dict:
    async with pg() as db:
        return await arena_service.ready(db, await db.get(Arena, arena_id), await db.get(User, user_id))


async def _live_games(pg, arena_id: int) -> list[tuple[int, int]]:
    async with pg() as db:
        rows = (await db.execute(select(Game.white_player_id, Game.black_player_id)
                                 .join(ArenaGame, ArenaGame.game_id == Game.id)
                                 .where(ArenaGame.arena_id == arena_id, Game.status == GameStatus.IN_PROGRESS))).all()
        return [(int(w), int(b)) for w, b in rows]


def _assert_sound(games: list[tuple[int, int]], waiting: set[int]) -> None:
    playing = [uid for pair in games for uid in pair]
    assert len(playing) == len(set(playing)), games              # nobody in two live games
    assert not set(playing) & waiting, (games, waiting)          # nobody both playing and waiting


async def test_two_players_pressing_play_at_once_get_one_game(pg, real_redis):
    arena_id, (a, b) = await _arena(pg, 2)
    # Both are on the list (their pages repeat "Play" every few seconds) and the next repeats arrive together.
    since = str(datetime.now(UTC).timestamp())
    await real_redis.hset(arena_service._wait_key(arena_id), mapping={str(a): since, str(b): since})
    await asyncio.gather(_ready(pg, arena_id, a), _ready(pg, arena_id, b))
    games = await _live_games(pg, arena_id)
    assert len(games) == 1
    _assert_sound(games, await arena_service.waiting_ids(arena_id))   # right after the race, not after a later poll


async def test_two_presses_racing_for_the_same_waiting_player(pg, real_redis):
    arena_id, (a, b, c) = await _arena(pg, 3)
    assert await _ready(pg, arena_id, c) == {"waiting": True}   # C waits; A and B both see C
    await asyncio.gather(_ready(pg, arena_id, a), _ready(pg, arena_id, b))
    games = await _live_games(pg, arena_id)
    assert len(games) == 1, games
    _assert_sound(games, await arena_service.waiting_ids(arena_id))
