"""
Two announcements of a custom tournament at once (task 47.1), on a real PostgreSQL: the organiser's limit of
tournaments ahead (src/services/event_rules.py, LEVELS) was a count, then an insert - two requests at once both counted
the old number. The organiser's row is locked until the commit now.

A gate after the count holds the first call until the second has counted too (or GATE_S passed), so the race is
certain; with the lock the second waits on the row and never reaches the gate in time. SQLite has no such
concurrency, so only this test proves it.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.core.config import settings
from src.core.errors import DomainError
from src.models.event import Event
from src.models.user import User
from src.services import event_rules, events

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


async def test_two_announcements_at_once_keep_the_newcomers_limit(pg, monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    async with pg() as db:
        newcomer = User(username="ev_newcomer", hashed_password="pw")
        db.add(newcomer)
        await db.commit()
        organizer_id = newcomer.id
    arrived: list[int] = []
    both = asyncio.Event()
    real_upcoming = events._upcoming

    async def counted_then_gated(db, user_id, now):
        found = await real_upcoming(db, user_id, now)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(events, "_upcoming", counted_then_gated)
    spec = event_rules.EventSpec(format="swiss", title="Club Friday", description="", base_time_ms=180_000,
                                 increment_ms=2_000, starts_at=datetime.now(UTC) + timedelta(hours=2), max_players=8,
                                 rounds=5)

    async def announce() -> str | None:
        async with pg() as db:
            try:
                await events.create(db, await db.get(User, organizer_id), spec)
            except DomainError as error:
                return error.code
        return None

    assert sorted(await asyncio.gather(announce(), announce()), key=str) == [None, "event_limit"]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Event)) == 1


async def test_two_players_racing_for_the_last_seat_one_gets_it(pg, monkeypatch):
    """
    Task 47.2: the participant cap is counted under the arena's root row lock (arena.join), so two players entering
    the last seat at once cannot both get it. A gate after the count makes the race certain without the lock.
    """
    from src.models.arena import ArenaPlayer
    from src.services import arena

    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    async with pg() as db:
        players = [User(username=f"ev_seat_{i}", hashed_password="pw") for i in range(3)]
        db.add_all(players)
        await db.commit()
        organizer_id, first, second = (p.id for p in players)
        made = await events.create(db, await db.get(User, organizer_id), event_rules.EventSpec(
            format="swiss", title="Last seat", description="", base_time_ms=180_000, increment_ms=2_000,
            starts_at=datetime.now(UTC) + timedelta(hours=2), max_players=2, rounds=5))
        await events.join(db, made["id"], await db.get(User, organizer_id))
    arrived: list[int] = []
    both = asyncio.Event()
    real_counts = arena._family_counts

    async def counted_then_gated(db, family_ids):
        found = await real_counts(db, family_ids)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(arena, "_family_counts", counted_then_gated)

    async def enter(user_id: int) -> str | None:
        async with pg() as db:
            try:
                await events.join(db, made["id"], await db.get(User, user_id))
            except DomainError as error:
                return error.code
        return None

    assert sorted(await asyncio.gather(enter(first), enter(second)), key=str) == [None, "event_full"]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ArenaPlayer)) == 2


async def test_leaving_at_the_start_never_deletes_a_seated_player(pg, monkeypatch):
    """
    Task 47.4a: a player leaves just as round one opens. leave takes the arena row before the entry (the order of
    advance_swiss) and reads the round again under it: either the entry is deleted before the round is seated, or the
    player is seated and withdraws - never a round-one game whose player row is gone (its points would be lost).
    """
    from src.models.arena import Arena, ArenaGame, ArenaPlayer
    from src.services import arena

    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    async with pg() as db:
        people = [User(username=f"ev_start_{i}", hashed_password="pw") for i in range(4)]
        db.add_all(people)
        await db.commit()
        ids = [p.id for p in people]
        made = await events.create(db, await db.get(User, ids[0]), event_rules.EventSpec(
            format="swiss", title="At the start", description="", base_time_ms=180_000, increment_ms=2_000,
            starts_at=datetime.now(UTC) + timedelta(hours=1), max_players=8, rounds=3))
        for user_id in ids:
            await events.join(db, made["id"], await db.get(User, user_id))
        arena_id = made["arena"]["id"]
        start = (await db.get(Arena, arena_id)).starts_at

    async def leave() -> None:
        async with pg() as db:
            await events.leave(db, made["id"], await db.get(User, ids[3]), now=start - timedelta(seconds=1))

    async def open_round() -> None:
        async with pg() as db:
            await arena.advance_swiss(db, await db.get(Arena, arena_id), now=start + timedelta(seconds=1))
            await db.commit()

    # The dangerous order, made certain: the round opens first, then the leave decided "before the start" arrives.
    await asyncio.wait_for(open_round(), 20)
    await asyncio.wait_for(leave(), 20)
    async with pg() as db:
        seated = {uid for g in (await db.execute(select(ArenaGame).where(ArenaGame.arena_id == arena_id))).scalars()
                  for uid in (g.white_id, g.black_id)}
        entries = set((await db.execute(select(ArenaPlayer.user_id).where(ArenaPlayer.arena_id == arena_id))).scalars())
    assert seated <= entries
