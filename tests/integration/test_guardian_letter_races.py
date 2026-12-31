"""
Guardian letters about a club table asked for twice at once (task 39.246, cold audit of 31.12.2026) on a real PostgreSQL.
email_links._guardian_letter counted the recent links and only then issued a new one, with no lock: a coach's double click
sent every guardian two letters, and two requests at once went past the address's daily allowance. The address's
letters are now counted and issued under its advisory lock. The first request is held after the lock (in the mail
provider's refusal check, just before the link is issued) until PostgreSQL shows the second queued on it. SQLite runs no
two transactions at once, so only these tests prove it.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.models.club import ClubMember
from src.models.email_token import EmailToken
from src.models.user import User
from src.services import club_table, clubs, email_links, mailer
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"),
                       reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GUARDIAN = "parent@example.org"


async def _two_clubs_with_kid(pg) -> tuple[tuple[int, int], tuple[int, int]]:
    """Two coaches' clubs with one child (kid mode, the guardian's address) not yet allowed in either table."""
    async with pg() as db:
        coaches = [User(username=f"race_coach_{n}", hashed_password="pw") for n in (1, 2)]
        kid = User(username="race_kid", hashed_password="pw", kid_mode=True, email=GUARDIAN)
        db.add_all([*coaches, kid])
        await db.commit()
        pairs = []
        for coach in coaches:
            club_id = (await clubs.create(db, coach, name=f"{coach.username} club", about=None))["id"]
            db.add(ClubMember(club_id=club_id, user_id=kid.id))
            await db.commit()
            pairs.append((coach.id, club_id))
        return pairs[0], pairs[1]


async def _ask_twice_at_once(pg, monkeypatch, first: tuple[int, int], second: tuple[int, int]) -> list[dict]:
    """Two ask_consents, the first held after the address's lock until the second is seen waiting on it."""
    held, release = asyncio.Event(), asyncio.Event()
    real_check = email_links._refuse_undeliverable

    async def check_after_release(db, email):
        if not held.is_set():                                  # only the first request is held, under the lock
            held.set()
            await release.wait()
        return await real_check(db, email)

    async def no_mail(to, subject, body):
        return None

    monkeypatch.setattr(email_links, "_refuse_undeliverable", check_after_release)
    monkeypatch.setattr(mailer, "send", no_mail)

    async def ask(coach_id: int, club_id: int) -> dict:
        async with pg() as db:
            counts = await club_table.ask_consents(db, await db.get(User, coach_id), club_id)
            await db.commit()
            return counts

    one = asyncio.create_task(ask(*first))
    await held.wait()
    two = asyncio.create_task(ask(*second))
    try:
        assert await another_waits_on_a_lock(pg), "the second request did not wait for the first"
    finally:
        release.set()
    return [await one, await two]


async def _letters(pg) -> int:
    async with pg() as db:
        return await db.scalar(select(func.count()).select_from(EmailToken).where(EmailToken.email == GUARDIAN))


async def test_a_double_click_sends_the_guardian_one_letter(pg, monkeypatch):
    club, _ = await _two_clubs_with_kid(pg)
    first, second = await _ask_twice_at_once(pg, monkeypatch, club, club)
    assert (first["asked"], second["asked"], second["pending"]) == (1, 0, 1)
    assert await _letters(pg) == 1


async def test_two_clubs_at_once_cannot_both_take_the_address_s_last_letter(pg, monkeypatch):
    """A child in two clubs: each club has its own resend window, the address one daily allowance - one letter left."""
    monkeypatch.setattr(email_links, "CLUB_CONSENT_LETTERS_PER_DAY", 1)
    first_club, second_club = await _two_clubs_with_kid(pg)
    first, second = await _ask_twice_at_once(pg, monkeypatch, first_club, second_club)
    assert (first["asked"], second["asked"], second["limited"]) == (1, 0, 1)
    assert await _letters(pg) == 1
