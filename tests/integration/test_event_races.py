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
