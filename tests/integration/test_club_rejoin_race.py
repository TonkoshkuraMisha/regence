"""
The player's own action on a club membership that waits for the guardian (clubs.rejoin, task 39.173), on a real
PostgreSQL, against the two writers it meets most: the player's withdrawal and the guardian's answer. SQLite takes no row
locks, so only these tests prove the order; a gate holds the join until PostgreSQL shows the other writer queued.

- The withdrawal (clubs.leave). A join read the membership again under the club's lock but did not lock the row, and a
  withdrawal takes no club lock: one committed between that read and the join's commit left the join's UPDATE with no
  row - StaleDataError, a 500 for the player. Now the join locks the row, so the withdrawal waits for it.
- The guardian's answer (clubs.confirm_guardian) while the child asks for a new letter - when "Send the letter again" is
  pressed, the guardian is the one most likely to be clicking. The answer locks the child's row (email_links._consume),
  then the club; the join locked the club, then the child: each held what the other waited for, and PostgreSQL aborted
  one (40P01, a 500). Now the join takes the child first too (independent review of 39.173).
"""

import asyncio
import os
import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.models.club import ClubMember
from src.models.user import User
from src.services import clubs, email_links, mailer, notifications
from tests.lock_probe import LOCK_WAIT_S, another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# How long the gate holds the join at most: past the probe's own wait, so a missing lock fails the probe, not the gate.
GATE_S = LOCK_WAIT_S + 5


async def _waiting_membership(pg) -> tuple[int, int]:
    """A coach's club and an adult whose membership still waits for a guardian (kid mode turned off since). Returns the
    club's id and the player's id."""
    async with pg() as db:
        coach = User(username="rejoin_coach", hashed_password="pw")
        player = User(username="rejoin_player", hashed_password="pw")
        db.add_all([coach, player])
        await db.commit()
        club = await clubs.create(db, coach, name="Rejoin club", about=None)
        db.add(ClubMember(club_id=club["id"], user_id=player.id, pending_guardian=True))
        await db.commit()
        return club["id"], player.id


async def test_a_withdrawal_waits_for_the_players_rejoin_instead_of_failing_it(pg, monkeypatch):
    club_id, player_id = await _waiting_membership(pg)
    in_gate, release = asyncio.Event(), asyncio.Event()
    real_students = clubs._students

    async def gated(db, gated_club_id):
        """The join stops here - after its locked read of the membership - until the withdrawal is seen waiting."""
        if not release.is_set():
            in_gate.set()
            try:
                await asyncio.wait_for(release.wait(), GATE_S)
            except TimeoutError:
                pass
        return await real_students(db, gated_club_id)

    async def no_delivery(user_id: int, notification: JsonObject | None) -> None:
        """Delivery to open tabs comes after the commit and is not part of the race."""

    monkeypatch.setattr(clubs, "_students", gated)
    monkeypatch.setattr(notifications, "deliver", no_delivery)

    async def rejoin() -> str:
        async with pg() as db:
            try:
                await clubs.rejoin(db, await db.get(User, player_id), club_id)
                return "back"
            except DomainError as refused:
                # The join committed, and the withdrawal took the membership before the join's answer read the club
                # back: the club page of a club the player has left answers club_not_found.
                return refused.code

    async def withdraw() -> None:
        async with pg() as db:
            await clubs.leave(db, await db.get(User, player_id), club_id)

    rejoining = asyncio.create_task(rejoin())
    await asyncio.wait_for(in_gate.wait(), GATE_S)
    withdrawing = asyncio.create_task(withdraw())
    try:
        assert await another_waits_on_a_lock(pg), "the withdrawal did not wait for the join's lock on the membership"
    finally:
        release.set()
        answer, _ = await asyncio.gather(rejoining, withdrawing)

    assert answer in ("back", "club_not_found")
    async with pg() as db:
        assert await db.scalar(select(ClubMember).where(ClubMember.user_id == player_id)) is None


async def test_the_guardians_answer_and_a_new_letter_at_the_same_moment_both_finish(pg, monkeypatch):
    letters: list[str] = []

    async def capture(to: str, subject: str, body: str) -> None:
        letters.append(body)

    async def no_delivery(user_id: int, notification: JsonObject | None) -> None:
        """Delivery to open tabs comes after the commit and is not part of the race."""

    monkeypatch.setattr(mailer, "send", capture)
    monkeypatch.setattr(notifications, "deliver", no_delivery)
    monkeypatch.setattr(email_links, "CLUB_CONSENT_RESEND_S", 0)   # the child's new letter is really issued
    async with pg() as db:
        coach = User(username="answer_coach", hashed_password="pw", coach_verified_at=datetime.now(UTC))
        child = User(username="answer_child", hashed_password="pw", kid_mode=True, email="family@example.org")
        db.add_all([coach, child])
        await db.commit()
        club = await clubs.create(db, coach, name="Answer club", about=None)
        db.add(ClubMember(club_id=club["id"], user_id=child.id, pending_guardian=True))
        await db.commit()
        await email_links.request_club_consent(db, child, club["id"], "Answer club", "answer_coach")
        club_id, child_id = club["id"], child.id
    found = re.search(r"token=([\w-]+)", letters[-1])
    assert found is not None
    token = found.group(1)

    in_gate, release = asyncio.Event(), asyncio.Event()
    real_lock = clubs._lock_club

    async def gated(db, gated_club_id):
        """The child's join stops here, holding its first locks, until the guardian's answer is seen waiting."""
        await real_lock(db, gated_club_id)
        if not in_gate.is_set():
            in_gate.set()
            try:
                await asyncio.wait_for(release.wait(), GATE_S)
            except TimeoutError:
                pass

    monkeypatch.setattr(clubs, "_lock_club", gated)

    async def ask_again() -> JsonObject:
        async with pg() as db:
            return await clubs.rejoin(db, await db.get(User, child_id), club_id)

    async def answer() -> JsonObject:
        async with pg() as db:
            return await clubs.confirm_guardian(db, token)

    asking = asyncio.create_task(ask_again())
    await asyncio.wait_for(in_gate.wait(), GATE_S)
    answering = asyncio.create_task(answer())
    try:
        assert await another_waits_on_a_lock(pg), "the guardian's answer did not wait for the child's join"
    finally:
        release.set()
        asked, answered = await asyncio.gather(asking, answering)   # a deadlock (40P01) would raise here

    assert asked["pending_guardian"] is True and len(letters) == 2   # the child's new letter went out
    assert answered == {"club": "Answer club", "username": "answer_child"}
    async with pg() as db:
        member = await db.scalar(select(ClubMember).where(ClubMember.user_id == child_id))
        assert member is not None and member.pending_guardian is False
