"""
Two announcements of a custom tournament at once (task 47.1), on a real PostgreSQL: the organiser's limit of
tournaments ahead (src/services/event_rules.py, LEVELS) was a count, then an insert - two requests at once both counted
the old number. The organiser's row is locked until the commit now.

A gate after the count holds the first call until the second has counted too (or GATE_S passed), so the race is
certain; with the lock the second waits on the row and never reaches the gate in time. SQLite has no such
concurrency, so only this test proves it.
"""

import asyncio
import contextvars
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


async def _gated_event_loads(monkeypatch) -> None:
    """Hold each caller after it has loaded the tournament until the other has too (or GATE_S passed)."""
    arrived: list[int] = []
    both = asyncio.Event()
    real_event = events._event

    async def loaded_then_gated(db, event_id):
        found = await real_event(db, event_id)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(events, "_event", loaded_then_gated)


async def _open_swiss(pg, prefix: str, players: int) -> tuple[dict, list[int]]:
    async with pg() as db:
        people = [User(username=f"{prefix}_{i}", hashed_password="pw") for i in range(players)]
        db.add_all(people)
        await db.commit()
        ids = [p.id for p in people]
        made = await events.create(db, await db.get(User, ids[0]), event_rules.EventSpec(
            format="swiss", title="Cancel race", description="", base_time_ms=180_000, increment_ms=2_000,
            starts_at=datetime.now(UTC) + timedelta(hours=2), max_players=8, rounds=3))
    return made, ids


async def test_two_cancels_at_once_cancel_once_and_tell_once(pg, monkeypatch):
    """Task 47.5a: both cancels loaded the tournament before either committed; the second reads it again under the lock."""
    from src.models.social import Notification

    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    made, ids = await _open_swiss(pg, "ev_cancel", 2)
    async with pg() as db:
        await events.join(db, made["id"], await db.get(User, ids[1]))
    await _gated_event_loads(monkeypatch)

    async def cancel() -> str | None:
        async with pg() as db:
            try:
                await events.cancel(db, made["id"], await db.get(User, ids[0]))
            except DomainError as error:
                return error.code
        return None

    assert sorted(await asyncio.gather(cancel(), cancel()), key=str) == [None, "event_cancel_closed"]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Notification).where(
            Notification.user_id == ids[1], Notification.kind == "event_cancelled")) == 1


async def test_a_join_racing_a_cancel_does_not_enter_the_cancelled_tournament(pg, monkeypatch):
    """
    Task 47.5a: the join passed its "cancelled?" check before the cancel committed, and reaches the arena only after
    it (made certain by holding the join right after it read the tournament, until the cancel is done - not later:
    from task 47.5c the join holds the arena row's lock the cancel needs): arena.join reads the arena again under its
    root lock and refuses - no ghost entry in a cancelled tournament, whose players were already told.
    """
    from src.models.arena import ArenaPlayer

    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    made, ids = await _open_swiss(pg, "ev_cjoin", 2)
    cancelled = asyncio.Event()
    joining = contextvars.ContextVar("joining", default=False)
    real_event = events._event

    async def read_then_wait_for_the_cancel(*args, **kwargs):
        found = await real_event(*args, **kwargs)
        if joining.get():
            await asyncio.wait_for(cancelled.wait(), 10)
        return found

    monkeypatch.setattr(events, "_event", read_then_wait_for_the_cancel)

    async def cancel() -> None:
        async with pg() as db:
            await events.cancel(db, made["id"], await db.get(User, ids[0]))
        cancelled.set()

    async def join() -> str | None:
        joining.set(True)
        async with pg() as db:
            try:
                await events.join(db, made["id"], await db.get(User, ids[1]))
            except DomainError as error:
                return error.code
        return None

    _, outcome = await asyncio.gather(cancel(), join())
    async with pg() as db:
        entered = await db.scalar(select(func.count()).select_from(ArenaPlayer).where(ArenaPlayer.user_id == ids[1]))
    assert (outcome, entered) == ("arena_finished", 0)


async def test_leaving_a_site_swiss_division_at_the_start_never_deletes_a_seated_player(pg, monkeypatch):
    """
    The owner report of 13.12.2026 lets every arena be left (arena.withdraw, POST /arenas/{id}/leave). A site Swiss opens
    numbered divisions; a player of division 2 leaves just as its round one opens. withdraw locks the root, then the
    division, then the entry, and reads the division's round under those locks: the seated player withdraws instead of
    being deleted with a game in play.
    """
    from src.models.arena import Arena, ArenaGame, ArenaPlayer
    from src.services import arena

    monkeypatch.setattr(arena, "SWISS_DIVISION_SIZE", 2)
    monkeypatch.setattr(arena, "SWISS_DIVISION_SLACK", 0)  # the fourth player opens division 2 (no slack, task 39.151)
    start = datetime.now(UTC) + timedelta(hours=1)
    async with pg() as db:
        root = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=start, ends_at=start + timedelta(hours=2),
                     format="swiss", rounds=3)
        people = [User(username=f"site_swiss_{i}", hashed_password="pw") for i in range(4)]
        db.add_all([root, *people])
        await db.commit()
        ids, root_id = [p.id for p in people], root.id
        for user_id in ids:
            await arena.join(db, await db.get(Arena, root_id), await db.get(User, user_id))
        division_id = await db.scalar(select(ArenaPlayer.arena_id).where(ArenaPlayer.user_id == ids[3]))
    assert division_id != root_id

    async def leave() -> None:
        async with pg() as db:
            await arena.withdraw(db, await db.get(Arena, root_id), ids[3], now=start - timedelta(seconds=1))
            await db.commit()

    async def open_round() -> None:
        async with pg() as db:
            await arena.advance_swiss(db, await db.get(Arena, division_id), now=start + timedelta(seconds=1))
            await db.commit()

    # The dangerous order, made certain: the round opens first, then the leave decided "before the start" arrives.
    await asyncio.wait_for(open_round(), 20)
    await asyncio.wait_for(leave(), 20)
    async with pg() as db:
        seated = {uid for g in (await db.execute(select(ArenaGame).where(ArenaGame.arena_id == division_id))).scalars()
                  for uid in (g.white_id, g.black_id)}
        entry = await db.scalar(select(ArenaPlayer).where(ArenaPlayer.arena_id == division_id,
                                                          ArenaPlayer.user_id == ids[3]))
    assert ids[3] in seated and entry is not None and entry.withdrawn_at is not None


async def test_a_leave_and_a_round_opening_at_once_never_lose_a_seated_player(pg, monkeypatch):
    """The same division, the two calls really in parallel: whichever takes the locks first, no seated player is gone."""
    from src.models.arena import Arena, ArenaGame, ArenaPlayer
    from src.services import arena

    monkeypatch.setattr(arena, "SWISS_DIVISION_SIZE", 2)
    monkeypatch.setattr(arena, "SWISS_DIVISION_SLACK", 0)  # the fourth player opens division 2 (no slack, task 39.151)
    start = datetime.now(UTC) + timedelta(hours=1)
    async with pg() as db:
        root = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=start, ends_at=start + timedelta(hours=2),
                     format="swiss", rounds=3)
        people = [User(username=f"site_par_{i}", hashed_password="pw") for i in range(4)]
        db.add_all([root, *people])
        await db.commit()
        ids, root_id = [p.id for p in people], root.id
        for user_id in ids:
            await arena.join(db, await db.get(Arena, root_id), await db.get(User, user_id))
        division_id = await db.scalar(select(ArenaPlayer.arena_id).where(ArenaPlayer.user_id == ids[3]))

    async def leave() -> None:
        async with pg() as db:
            await arena.withdraw(db, await db.get(Arena, root_id), ids[3], now=start - timedelta(seconds=1))
            await db.commit()

    async def open_round() -> None:
        async with pg() as db:
            await arena.advance_swiss(db, await db.get(Arena, division_id), now=start + timedelta(seconds=1))
            await db.commit()

    await asyncio.wait_for(asyncio.gather(leave(), open_round()), 20)
    async with pg() as db:
        seated = {uid for g in (await db.execute(select(ArenaGame).where(ArenaGame.arena_id == division_id))).scalars()
                  for uid in (g.white_id, g.black_id)}
        entries = set((await db.execute(select(ArenaPlayer.user_id).where(ArenaPlayer.arena_id == division_id))).scalars())
    assert seated <= entries


async def test_coming_back_and_leaving_at_once_never_delete_a_started_entry(pg):
    """After the start a leave and a join (come back) race: the root lock orders them; the entry and its games stay."""
    from src.models.arena import Arena, ArenaPlayer
    from src.services import arena

    now = datetime.now(UTC)
    async with pg() as db:
        root = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                     ends_at=now + timedelta(hours=1))
        user = User(username="site_back", hashed_password="pw")
        db.add_all([root, user])
        await db.commit()
        root_id, user_id = root.id, user.id
        await arena.join(db, await db.get(Arena, root_id), await db.get(User, user_id))
        await arena.withdraw(db, await db.get(Arena, root_id), user_id)
        await db.commit()

    async def come_back() -> None:
        async with pg() as db:
            player = await arena.join(db, await db.get(Arena, root_id), await db.get(User, user_id))
            if arena.come_back(player):
                await db.commit()

    async def leave() -> None:
        async with pg() as db:
            await arena.withdraw(db, await db.get(Arena, root_id), user_id)
            await db.commit()

    await asyncio.wait_for(asyncio.gather(come_back(), leave()), 20)
    async with pg() as db:
        entries = (await db.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == root_id))).scalars().all()
    assert len(entries) == 1                          # one entry, never deleted after the start, never doubled


async def test_two_forbidden_pairs_at_once_keep_the_limit(pg, monkeypatch):
    """
    Task 47.3c: the organiser's forbidden pairs are counted under the arena row lock (events._lock_running), so two
    requests at the last free place cannot both add a pair. A gate after the count makes the race certain without the
    lock; with it the second request waits on the row and counts the first one's pair.
    """
    from src.models.arena import ArenaPlayer
    from src.models.event import EventForbiddenPair

    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    monkeypatch.setattr(event_rules, "FORBIDDEN_PAIRS_MAX", 1)
    async with pg() as db:
        people = [User(username=f"ev_apart_{i}", hashed_password="pw") for i in range(5)]
        db.add_all(people)
        await db.commit()
        organizer_id = people[0].id
        made = await events.create(db, people[0], event_rules.EventSpec(
            format="swiss", title="Apart", description="", base_time_ms=180_000, increment_ms=2_000,
            starts_at=datetime.now(UTC) + timedelta(hours=2), max_players=8, rounds=5))
        for person in people[1:]:
            await events.join(db, made["id"], person)
        entries = list((await db.execute(select(ArenaPlayer.id).order_by(ArenaPlayer.id))).scalars())
    arrived: list[int] = []
    both = asyncio.Event()
    real_pairs = events._forbidden_pairs

    async def counted_then_gated(db, event_id):
        found = await real_pairs(db, event_id)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(events, "_forbidden_pairs", counted_then_gated)

    async def forbid(first: int, second: int) -> str | None:
        async with pg() as db:
            try:
                await events.forbid_pair(db, made["id"], await db.get(User, organizer_id), first, second)
            except DomainError as error:
                return error.code
        return None

    results = await asyncio.gather(forbid(entries[0], entries[1]), forbid(entries[2], entries[3]))
    assert sorted(results, key=str) == [None, "event_pairs_limit"]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(EventForbiddenPair)) == 1


async def test_a_player_leaving_before_the_start_takes_their_forbidden_pairs(pg, monkeypatch):
    """Task 47.3c: a pair names two entries; leaving before the start deletes the entry and, by the cascade, the pair."""
    from src.models.event import EventForbiddenPair

    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    async with pg() as db:
        people = [User(username=f"ev_leave_{i}", hashed_password="pw") for i in range(3)]
        db.add_all(people)
        await db.commit()
        made = await events.create(db, people[0], event_rules.EventSpec(
            format="swiss", title="Apart", description="", base_time_ms=180_000, increment_ms=2_000,
            starts_at=datetime.now(UTC) + timedelta(hours=2), max_players=8, rounds=5))
        for person in people[1:]:
            await events.join(db, made["id"], person)
        listed = await events.roster(db, made["id"], people[0])
        first, second = (p["entry"] for p in listed["players"])
        assert (await events.forbid_pair(db, made["id"], people[0], first, second))["forbidden_pairs"]
        await events.leave(db, made["id"], people[2])
        assert (await events.roster(db, made["id"], people[0]))["forbidden_pairs"] == []
        assert await db.scalar(select(func.count()).select_from(EventForbiddenPair)) == 0
