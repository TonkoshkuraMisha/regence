"""
The player's own action on a club membership that waits for the guardian (clubs.rejoin, task 39.173) while the player
withdraws it (clubs.leave), on a real PostgreSQL. A join read the membership again under the club's lock but did not lock
the row, and a withdrawal takes no club lock: one committed between that read and the join's commit left the join's
UPDATE with no row - StaleDataError, a 500 for the player. Now the join locks the row (after the player's row, the order
of hold_for_kid_mode), so the withdrawal waits for it. SQLite takes no row locks, so only this test proves it: a gate
holds the join after its locked read until PostgreSQL shows the withdrawal queued behind it.
"""

import asyncio
import os

import pytest
from sqlalchemy import select

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.models.club import ClubMember
from src.models.user import User
from src.services import clubs, notifications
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
