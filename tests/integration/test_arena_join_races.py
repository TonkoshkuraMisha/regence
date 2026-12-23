"""
Arena entry on a real PostgreSQL (task 42.8, external review of 07.12). Joining takes the arena family's root row lock,
and a reminder is written with INSERT ... ON CONFLICT DO NOTHING, so:
- two players joining when the last division is full get two divisions with different numbers (they used to create two
  divisions with the same number);
- a double click on "Join" gives one entry, not a unique-key error (500);
- a double click on "Remind me" gives one reminder, not a unique-key error;
- a late entrant racing the round that finishes a lonely Swiss division (task 39.145) goes past it: the round opening
  holds the division's row until its commit, and the entrant's key-share read waits and sees it finished - it used to
  land in it and never play.
SQLite does not enforce FOR UPDATE, so only these tests prove it. A gate holds each caller after its read until the other
has read too (up to GATE_S): without the protection both act on the same stale read. The reminder has no read left to
gate - the two inserts simply run at once.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.models.arena import Arena, ArenaPlayer, ArenaReminder
from src.models.user import User
from src.services import arena

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


def _gate(monkeypatch, name: str) -> None:
    """Hold each caller of arena.<name> after it returns until two callers have arrived (or GATE_S passed)."""
    arrived: list[int] = []
    both = asyncio.Event()
    original = getattr(arena, name)

    async def gated(*args, **kwargs):
        result = await original(*args, **kwargs)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return result

    monkeypatch.setattr(arena, name, gated)


async def _users(pg, *names: str) -> list[int]:
    async with pg() as db:
        users = [User(username=name, hashed_password="pw") for name in names]
        db.add_all(users)
        await db.commit()
        return [u.id for u in users]


async def _arena(pg, starts_in: timedelta, **extra) -> int:
    async with pg() as db:
        now = datetime.now(UTC)
        item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now + starts_in,
                     ends_at=now + starts_in + timedelta(hours=1), **extra)
        db.add(item)
        await db.commit()
        return item.id


async def _join(pg, arena_id: int, user_id: int) -> str:
    async with pg() as db:
        try:
            await arena.join(db, await db.get(Arena, arena_id), await db.get(User, user_id))
            return "ok"
        except Exception as exc:  # the test reports what happened instead of failing inside the gather
            return type(exc).__name__


async def test_two_joins_on_a_full_division_open_two_numbered_divisions(pg, monkeypatch):
    monkeypatch.setattr(arena, "DIVISION_SIZE", 1)
    first, second, third = await _users(pg, "aj_first", "aj_second", "aj_third")
    arena_id = await _arena(pg, timedelta(minutes=-5))
    assert await _join(pg, arena_id, first) == "ok"
    _gate(monkeypatch, "divisions")
    assert await asyncio.gather(_join(pg, arena_id, second), _join(pg, arena_id, third)) == ["ok", "ok"]
    async with pg() as db:
        numbers = list((await db.execute(select(Arena.division).where(
            (Arena.id == arena_id) | (Arena.parent_id == arena_id)))).scalars())
    assert sorted(numbers) == [1, 2, 3]


async def test_a_double_join_gives_one_entry(pg, monkeypatch):
    (player,) = await _users(pg, "aj_double")
    arena_id = await _arena(pg, timedelta(minutes=-5))
    _gate(monkeypatch, "divisions")
    assert await asyncio.gather(_join(pg, arena_id, player), _join(pg, arena_id, player)) == ["ok", "ok"]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ArenaPlayer).where(ArenaPlayer.user_id == player)) == 1


async def test_a_late_entrant_racing_the_round_that_finishes_a_lonely_division_goes_past_it(pg, monkeypatch):
    from src.services import conferences

    monkeypatch.setattr(arena, "SWISS_DIVISION_SIZE", 2)
    first, second, alone, late = await _users(pg, "aj_sw_first", "aj_sw_second", "aj_sw_alone", "aj_sw_late")
    swiss_id = await _arena(pg, timedelta(minutes=-5), format="swiss", rounds=5)
    for user in (first, second, alone):
        assert await _join(pg, swiss_id, user) == "ok"
    async with pg() as db:
        lonely_id = await db.scalar(select(ArenaPlayer.arena_id).where(ArenaPlayer.user_id == alone))
    assert lonely_id != swiss_id

    holding, chosen = asyncio.Event(), asyncio.Event()
    open_round, conference_of = arena._open_round, conferences.conference_of

    async def held_open_round(*args, **kwargs):
        result = await open_round(*args, **kwargs)  # the lonely division is finished, not committed yet
        chosen.clear()
        holding.set()
        try:
            await asyncio.wait_for(chosen.wait(), GATE_S)  # until the entrant has chosen its division
        except TimeoutError:
            pass
        return result

    def signalling_conference_of(country):
        chosen.set()  # join asks for it right after it has chosen the division
        return conference_of(country)

    monkeypatch.setattr(arena, "_open_round", held_open_round)
    monkeypatch.setattr(conferences, "conference_of", signalling_conference_of)

    async def advance() -> str:
        async with pg() as db:
            await arena.advance_swiss(db, await db.get(Arena, lonely_id))
            await db.commit()
            return "ok"

    async def join_late() -> str:
        await asyncio.wait_for(holding.wait(), 10 * GATE_S)
        return await _join(pg, swiss_id, late)

    assert await asyncio.gather(advance(), join_late()) == ["ok", "ok"]
    async with pg() as db:
        placed = await db.scalar(select(ArenaPlayer.arena_id).where(ArenaPlayer.user_id == late))
        lonely, division = await db.get(Arena, lonely_id), await db.get(Arena, placed)
    assert lonely.finished_at is not None and placed != lonely_id
    assert (division.parent_id, division.division, division.finished_at) == (swiss_id, 3, None)


async def test_a_double_remind_me_gives_one_reminder(pg):
    (player,) = await _users(pg, "aj_remind")
    arena_id = await _arena(pg, timedelta(hours=2))

    async def remind() -> str:
        async with pg() as db:
            try:
                await arena.set_reminder(db, await db.get(Arena, arena_id), player, True)
                return "ok"
            except Exception as exc:
                return type(exc).__name__

    assert await asyncio.gather(remind(), remind()) == ["ok", "ok"]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ArenaReminder)) == 1
