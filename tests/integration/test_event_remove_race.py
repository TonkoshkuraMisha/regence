"""
The organiser removes a player at the moment the player presses "Enter" again (task 47.5), on a real PostgreSQL: entry asked
"was this player removed?", then wrote the entry - a removal committed between the two let the removed player back
in. Entry now asks under the arena row's lock, the lock removal holds, so the two are serialised.

A gate after the question holds the entry until the removal has finished (or GATE_S passed), so the race is certain;
with the lock the removal waits on the row and the gate times out. SQLite has no such concurrency, so only this test
proves it.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.core.errors import DomainError
from src.models.arena import ArenaPlayer
from src.models.event import Event, EventAction
from src.models.user import User
from src.services import event_rules, events

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


async def test_a_removed_player_never_slips_back_in(pg, monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)
    async with pg() as db:
        organiser = User(username="ev_remover", hashed_password="pw")
        player = User(username="ev_removed", hashed_password="pw")
        db.add_all([organiser, player])
        await db.commit()
        spec = event_rules.EventSpec(format="swiss", title="Club Friday", description="", base_time_ms=180_000,
                                     increment_ms=2_000, starts_at=datetime.now(UTC) + timedelta(hours=2),
                                     max_players=8, rounds=5)
        event_id = (await events.create(db, organiser, spec))["id"]
        await events.join(db, event_id, player)
        organiser_id, player_id = organiser.id, player.id
        event = await db.get(Event, event_id)
        entry_id = await db.scalar(select(ArenaPlayer.id).where(ArenaPlayer.arena_id == event.arena_id))
    # The player presses "Enter" again (a second tab, a double click) while the organiser removes them: before the
    # start a removal deletes the entry, and an entry that asked before the removal wrote a new one after it.

    asked = asyncio.Event()
    removal_done = asyncio.Event()
    real_removed = events._removed
    gated: list[int] = []

    async def asked_then_gated(db, event_id_, user_id):
        found = await real_removed(db, event_id_, user_id)
        if not gated:
            gated.append(1)
            asked.set()
            try:
                await asyncio.wait_for(removal_done.wait(), GATE_S)
            except TimeoutError:
                pass
        return found

    monkeypatch.setattr(events, "_removed", asked_then_gated)

    async def enter() -> str | None:
        async with pg() as db:
            try:
                await events.join(db, event_id, await db.get(User, player_id))
            except DomainError as error:
                return error.code
        return None

    async def remove() -> str | None:
        await asked.wait()
        async with pg() as db:
            try:
                await events.remove(db, event_id, await db.get(User, organiser_id), entry_id, "conduct")
            except DomainError as error:
                return error.code
            finally:
                removal_done.set()
        return None

    await asyncio.gather(enter(), remove())
    async with pg() as db:
        removed = await db.scalar(select(EventAction.id).where(EventAction.kind == "removed",
                                                               EventAction.target_id == player_id))
        entered = await db.scalar(select(ArenaPlayer.id).where(ArenaPlayer.user_id == player_id))
    # Either the removal found the entry and removed it, or (entry first) it found none - never both an entry and a
    # removal on record.
    assert not (removed is not None and entered is not None)
