"""
"Play" racing "Leave" in an arena (task 39.234, cold audit of 30.12.2026) on a real PostgreSQL and Redis. arena.ready
reads the entries without a lock and starts the game later; withdraw marks the entry left under its locks. A press that
had read the opponent (or the presser) present before the leave committed used to start a game against a player who
had left: it was then cancelled for the missing first move, the other waited for nothing, and the one who left got a
no-show in an arena they had quit. Now the game's own transaction locks both entries (in user id order) and refuses the
pair when either has left (_arena_row): the opponent's leave sends the presser on to the next waiting player, the
presser's own leave answers event_withdrawn, and no game is written. A gate holds the press just before it starts the
game until the leave has committed, so the press certainly read the entries first. SQLite runs no two transactions at
once, so only these tests prove it.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from src.core.errors import DomainError
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import arena as arena_service
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL") or not os.getenv("TEST_REDIS_URL"),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

GATE_S = 2.0


async def _arena(pg, players: int) -> tuple[int, list[int]]:
    now = datetime.now(UTC)
    async with pg() as db:
        users = [User(username=f"leaver_{i}", hashed_password="pw") for i in range(players)]
        arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                      ends_at=now + timedelta(hours=1))
        db.add_all([*users, arena])
        await db.flush()
        db.add_all([ArenaPlayer(arena_id=arena.id, user_id=u.id, rating=1500 + i) for i, u in enumerate(users)])
        await db.commit()
        return arena.id, [u.id for u in users]


@pytest.fixture
def held_before_the_start(monkeypatch):
    """Holds the press just before it starts the game (the colour count, arena._whites) until `release` is set."""
    reached, release = asyncio.Event(), asyncio.Event()
    original = arena_service._whites

    async def gated(db, arena_id, user_id):
        if not reached.is_set():
            reached.set()
            try:
                await asyncio.wait_for(release.wait(), GATE_S)
            except TimeoutError:
                pass
        return await original(db, arena_id, user_id)

    monkeypatch.setattr(arena_service, "_whites", gated)
    return reached, release


async def _press(pg, arena_id: int, user_id: int) -> dict:
    async with pg() as db:
        return await arena_service.ready(db, await db.get(Arena, arena_id), await db.get(User, user_id))


async def _leave_when_reached(pg, arena_id: int, user_id: int, reached: asyncio.Event, release: asyncio.Event) -> None:
    """The leave of `user_id`, committed while the press is held, as POST /arenas/{id}/withdraw does it."""
    await reached.wait()
    try:
        async with pg() as db:
            entry_arena_id = await arena_service.withdraw(db, await db.get(Arena, arena_id), user_id)
            await db.commit()
        await arena_service.leave_waiting(entry_arena_id, user_id)
    finally:
        release.set()


async def _games(pg, arena_id: int) -> list[int]:
    """The arena's games - and every game row at all must be one of them: a refused pair leaves no game behind."""
    async with pg() as db:
        arena_games = list((await db.execute(select(Game.id).join(ArenaGame, ArenaGame.game_id == Game.id)
                                             .where(ArenaGame.arena_id == arena_id))).scalars())
        assert list((await db.execute(select(Game.id).order_by(Game.id))).scalars()) == sorted(arena_games)
        return arena_games


async def _left(pg, arena_id: int, user_id: int) -> bool:
    async with pg() as db:
        return await db.scalar(select(ArenaPlayer.withdrawn_at).where(
            ArenaPlayer.arena_id == arena_id, ArenaPlayer.user_id == user_id)) is not None


async def test_an_opponent_who_left_meanwhile_is_not_paired(pg, real_redis, held_before_the_start):
    reached, release = held_before_the_start
    arena_id, (a, b) = await _arena(pg, 2)
    assert await _press(pg, arena_id, a) == {"waiting": True}    # A waits; B's press reads A present
    pressed, _ = await asyncio.gather(_press(pg, arena_id, b), _leave_when_reached(pg, arena_id, a, reached, release))
    assert reached.is_set()
    assert pressed == {"waiting": True}
    assert await _games(pg, arena_id) == []                       # the line that proves the claim: no game with A
    assert await _left(pg, arena_id, a)
    assert a not in await arena_service.waiting_ids(arena_id)


async def test_the_next_waiting_player_is_tried_after_one_who_left(pg, real_redis, held_before_the_start):
    reached, release = held_before_the_start
    arena_id, (a, b, c) = await _arena(pg, 3)
    # A and C both wait (their pages repeat "Play"); A is nearer to B by rating, C is next.
    since = str(datetime.now(UTC).timestamp())
    await real_redis.hset(arena_service._wait_key(arena_id), mapping={str(a): since, str(c): since})
    pressed, _ = await asyncio.gather(_press(pg, arena_id, b), _leave_when_reached(pg, arena_id, a, reached, release))
    assert "game_id" in pressed
    async with pg() as db:
        game = await db.get(Game, pressed["game_id"])
        assert {game.white_player_id, game.black_player_id} == {b, c}
    assert await _games(pg, arena_id) == [pressed["game_id"]]


async def test_a_presser_who_left_meanwhile_gets_no_game(pg, real_redis, held_before_the_start):
    reached, release = held_before_the_start
    arena_id, (a, b) = await _arena(pg, 2)
    assert await _press(pg, arena_id, a) == {"waiting": True}
    pressed, _ = await asyncio.gather(_press(pg, arena_id, b), _leave_when_reached(pg, arena_id, b, reached, release),
                                      return_exceptions=True)
    assert isinstance(pressed, DomainError) and pressed.code == "event_withdrawn"
    assert await _games(pg, arena_id) == []
    assert a in await arena_service.waiting_ids(arena_id)        # the opponent, still present, waits on


async def test_a_leave_still_committing_holds_the_start_until_it_lands(pg, real_redis, held_before_the_start):
    """Review of 39.234: the leave has marked the entry but not committed when the press reaches the game's transaction.
    A plain read would see the entry as it was and start the game; the entry lock waits for the leave's commit and then
    sees it. The leave commits only once the press is waiting on that lock (tests.lock_probe), so the press
    certainly got there first."""
    reached, release = held_before_the_start
    arena_id, (a, b) = await _arena(pg, 2)
    assert await _press(pg, arena_id, a) == {"waiting": True}

    async def leave_committing_late() -> bool:
        await reached.wait()
        async with pg() as db:
            await arena_service.withdraw(db, await db.get(Arena, arena_id), a)
            await db.flush()                                         # marked, not committed
            release.set()
            waited = await another_waits_on_a_lock(pg)
            await db.commit()
        await arena_service.leave_waiting(arena_id, a)
        return waited

    pressed, waited = await asyncio.gather(_press(pg, arena_id, b), leave_committing_late())
    assert waited, "the press waited on the entry lock"             # the line that proves the lock is needed
    assert pressed == {"waiting": True}
    assert await _games(pg, arena_id) == []


@pytest.mark.parametrize("in_a_division", [False, True])
async def test_a_start_holding_the_entries_and_a_leave_holding_the_arena_do_not_deadlock(pg, in_a_division):
    """
    Task 39.239 (cold audit of 31.12.2026): the game's transaction locked both entries and then inserted the ArenaGame,
    whose foreign key check takes FOR KEY SHARE on the arena row; a leave locks the arena row FOR UPDATE first and then
    the entry. Start first, leave second: each waited on the other, and PostgreSQL aborted one with a deadlock - a 500.
    Now the start takes the arena row (FOR SHARE) before the entries, the order the leave takes them in, so the leave
    waits for the game's commit and then leaves a game in play.
    """
    arena_id, (a, b) = await _arena(pg, 2)
    if in_a_division:                     # the pair plays in a second division: the leave locks the root, then it
        async with pg() as db:
            root = await db.get(Arena, arena_id)
            division = Arena(parent_id=root.id, division=2, base_time_ms=root.base_time_ms,
                             increment_ms=root.increment_ms, starts_at=root.starts_at, ends_at=root.ends_at)
            db.add(division)
            await db.flush()
            await db.execute(update(ArenaPlayer).where(ArenaPlayer.arena_id == arena_id).values(arena_id=division.id))
            await db.commit()
            arena_id = division.id
    async with pg() as db:
        game = Game(white_player_id=a, black_player_id=b, status=GameStatus.IN_PROGRESS)
        db.add(game)
        await db.commit()
        game_id = game.id

    async def leave() -> None:
        async with pg() as db2:
            await arena_service.withdraw(db2, await db2.get(Arena, arena_id), a)
            await db2.commit()

    async with pg() as db:
        await arena_service._arena_row(arena_id, a, b)(db, game_id)     # the entries are locked, the row is pending
        task = asyncio.create_task(leave())
        try:
            assert await another_waits_on_a_lock(pg), "the leave did not wait for the start"
        finally:
            await db.commit()                                           # the insert of the ArenaGame
    await task
    assert await _games(pg, arena_id) == [game_id]
    assert await _left(pg, arena_id, a)
