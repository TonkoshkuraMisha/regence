"""
Kid mode turned on while the same player joins a club, on a real PostgreSQL (task 39.165). The join read "not a child"
from the request's user, the switch held the memberships it could see, and the join's new membership, committed after the
switch's statement, stayed a full one with no guardian asked. Now the join reads kid mode with the player's row held FOR
SHARE until its commit (clubs._admit), and the switch locks that row before any membership row: the switch waits and then
holds the join's membership too. SQLite takes no row locks, so only these tests prove it. A gate holds the join after its
read until PostgreSQL shows the switch queued behind it.

The switch is the route itself (src/api/account.py set_kid_mode), so its writes come in the route's order. Its first
write, club_table.forget_consents, locks the player before it clears the memberships' table consents. A join also takes
the player before the membership: the club, then the player FOR SHARE, then the membership it adds or confirms. The
second test is the case the independent review of 39.165 asked about: a membership that waited for a guardian, confirmed
by the player's own join (task 39.93) while the switch runs. The two never wait on each other in a cycle (no 40P01), and
the membership ends up held.
"""

import asyncio
import os

import pytest
from sqlalchemy import select

from src.api.account import KidModeRequest, set_kid_mode
from src.core.errors import DomainError
from src.core.security import hash_password
from src.models.club import ClubMember
from src.models.user import User
from src.services import clubs
from tests.lock_probe import LOCK_WAIT_S, another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# How long the gate holds the join at most: past the probe's own wait, so a missing lock fails the probe, not the gate.
GATE_S = LOCK_WAIT_S + 5
# The player's password: the switch route checks it.
PASSWORD = "race-password-1"


async def _club_and_player(pg, *, waiting: bool) -> tuple[int, str]:
    """A coach's club and a player not in kid mode; with waiting, the player's membership waits for a guardian - held
    in an earlier kid-mode period that the guardian's code has ended since. Returns the player's id and the invite code."""
    async with pg() as db:
        coach = User(username="hold_coach", hashed_password="pw")
        player = User(username="hold_player", hashed_password=await hash_password(PASSWORD))
        db.add_all([coach, player])
        await db.commit()
        club = await clubs.create(db, coach, name="Race club", about=None)
        if waiting:
            db.add(ClubMember(club_id=club["id"], user_id=player.id, pending_guardian=True))
            await db.commit()
        return player.id, club["invite_code"]


async def _join_while_the_switch_runs(pg, monkeypatch, player_id: int, code: str) -> str:
    """The player's join, held after its kid-mode read, while the switch route turns kid mode on. Both must finish
    (gather re-raises a deadlock), the switch having waited for the join. Returns the join's answer."""
    in_gate, release = asyncio.Event(), asyncio.Event()
    real_students = clubs._students

    async def gated(db, club_id):
        """The join stops here - after its kid-mode read - until the switch is seen waiting (or the gate times out)."""
        if not release.is_set():
            in_gate.set()
            try:
                await asyncio.wait_for(release.wait(), GATE_S)
            except TimeoutError:
                pass
        return await real_students(db, club_id)

    monkeypatch.setattr(clubs, "_students", gated)

    async def join() -> str:
        async with pg() as db:
            try:
                await clubs.join(db, await db.get(User, player_id), code)
                return "joined"
            except DomainError as refused:
                # The join committed, and the switch held the membership before the join's own answer read the club
                # back: the club page of a club the player is not (yet) in answers club_not_found.
                return refused.code

    async def turn_on() -> None:
        async with pg() as db:
            user = await db.get(User, player_id)
            assert user is not None
            await set_kid_mode(KidModeRequest(enabled=True, password=PASSWORD), user, db)

    joining = asyncio.create_task(join())
    await asyncio.wait_for(in_gate.wait(), GATE_S)
    switching = asyncio.create_task(turn_on())
    try:
        assert await another_waits_on_a_lock(pg), "the switch did not wait for the join's kid-mode read"
    finally:
        release.set()
        answer, _ = await asyncio.gather(joining, switching)
    return answer


async def _membership(pg, player_id: int) -> ClubMember | None:
    """The player's only membership, read afresh."""
    async with pg() as db:
        return await db.scalar(select(ClubMember).where(ClubMember.user_id == player_id))


async def test_kid_mode_turned_on_during_a_join_holds_the_new_membership(pg, real_redis, monkeypatch):
    player_id, code = await _club_and_player(pg, waiting=False)
    assert await _join_while_the_switch_runs(pg, monkeypatch, player_id, code) in ("joined", "club_not_found")
    member = await _membership(pg, player_id)
    assert member is not None and member.pending_guardian is True


async def test_kid_mode_turned_on_while_the_player_confirms_a_waiting_membership_holds_it(pg, real_redis, monkeypatch):
    player_id, code = await _club_and_player(pg, waiting=True)
    assert await _join_while_the_switch_runs(pg, monkeypatch, player_id, code) in ("joined", "club_not_found")
    member = await _membership(pg, player_id)
    assert member is not None and member.pending_guardian is True
