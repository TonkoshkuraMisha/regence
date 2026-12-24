"""
Kid mode turned on while the same player joins a club, on a real PostgreSQL (task 39.165). The join read "not a child"
from the request's user, the switch held the memberships it could see, and the join's new membership, committed after the
switch's statement, stayed a full one with no guardian asked. Now the join reads kid mode with the player's row held FOR
SHARE until its commit (clubs._admit), and the switch locks that row before holding (clubs.hold_for_kid_mode): the switch
waits and then holds the new membership too. SQLite takes no row locks, so only this test proves it. A gate holds the join
after its read until PostgreSQL shows the switch queued behind it.
"""

import asyncio
import os

import pytest
from sqlalchemy import select

from src.core.errors import DomainError
from src.models.club import ClubMember
from src.models.user import User
from src.services import clubs, kid_mode
from tests.lock_probe import LOCK_WAIT_S, another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# How long the gate holds the join at most: past the probe's own wait, so a missing lock fails the probe, not the gate.
GATE_S = LOCK_WAIT_S + 5


async def test_kid_mode_turned_on_during_a_join_holds_the_new_membership(pg, real_redis, monkeypatch):
    async with pg() as db:
        coach = User(username="hold_coach", hashed_password="pw")
        player = User(username="hold_player", hashed_password="pw")
        db.add_all([coach, player])
        await db.commit()
        club = await clubs.create(db, coach, name="Race club", about=None)
        player_id, code = player.id, club["invite_code"]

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
                # The join committed and the switch held it before the join's own answer read the club back.
                return refused.code

    async def turn_on() -> None:
        async with pg() as db:
            user = await db.get(User, player_id)
            assert user is not None
            kid_mode.enable(user, None)
            await clubs.hold_for_kid_mode(db, player_id)
            await db.commit()

    joining = asyncio.create_task(join())
    await asyncio.wait_for(in_gate.wait(), GATE_S)
    switching = asyncio.create_task(turn_on())
    try:
        assert await another_waits_on_a_lock(pg), "the switch did not wait for the join's kid-mode read"
    finally:
        release.set()
        answer, _ = await asyncio.gather(joining, switching)
    assert answer in ("joined", "club_not_found")

    async with pg() as db:
        member = await db.scalar(select(ClubMember).where(ClubMember.user_id == player_id))
        assert member is not None and member.pending_guardian is True
