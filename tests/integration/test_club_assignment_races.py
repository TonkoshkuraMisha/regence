"""
Two homeworks taking a club's last place of the day at once (task 39.245, cold audit of 31.12.2026) on a real
PostgreSQL. clubs.assign counts the day's homeworks under a lock of the club's row: the second waits until the first
commits, counts it and is refused with club_assignments_daily, so a club never gets more than ASSIGNMENTS_PER_DAY. The
first homework is held open (just before its notifications) until PostgreSQL shows the second queued on a lock. SQLite
runs no two transactions at once, so only this test proves it.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.club import ClubAssignment
from src.models.user import User
from src.services import club_rules, clubs
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"),
                       reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

ITEMS = [{"kind": "theme", "id": "fork"}]


async def test_two_homeworks_at_once_cannot_both_take_the_last_place(pg, monkeypatch):
    monkeypatch.setattr(club_rules, "ASSIGNMENTS_PER_DAY", 1)
    async with pg() as db:
        coach = User(username="race_coach", hashed_password="pw")
        db.add(coach)
        await db.commit()
        club_id = (await clubs.create(db, coach, name="Race club", about=None))["id"]
        coach_id = coach.id

    held, release = asyncio.Event(), asyncio.Event()
    original = clubs._students

    async def students_after_release(db, club_id_):
        if not held.is_set():                              # only the first homework is held, under its club lock
            held.set()
            await release.wait()
        return await original(db, club_id_)

    monkeypatch.setattr(clubs, "_students", students_after_release)

    async def give(title: str) -> str:
        async with pg() as db:
            try:
                await clubs.assign(db, await db.get(User, coach_id), club_id, title=title, note=None, due_at=None,
                                   items=ITEMS)
            except DomainError as exc:
                return exc.code
            return "given"

    first = asyncio.create_task(give("first"))
    await held.wait()
    second = asyncio.create_task(give("second"))
    try:
        assert await another_waits_on_a_lock(pg), "the second homework did not wait for the first"
    finally:
        release.set()
    assert (await first, await second) == ("given", "club_assignments_daily")
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ClubAssignment)) == 1
