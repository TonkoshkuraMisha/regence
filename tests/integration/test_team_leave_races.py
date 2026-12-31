"""
Two members of one team leaving at the same moment (task 39.238, cold audit of 31.12.2026) on a real PostgreSQL.
league.remove_member used to lock only the leaving player's membership row. In READ COMMITTED each leave still saw the
other's uncommitted-deleted row, so with the last two members leaving nobody deleted the team: it stayed empty, hidden
from the league table, its name taken forever. With three members, the owner and the heir leaving at once left the team
owned by a player who had gone. Now the team's row is locked first: the second leave waits until the first commits and
then sees it. The first leave is held open until PostgreSQL shows the second one queued on a lock, so the race is proved
by the database, not by timing. SQLite runs no two transactions at once, so only these tests prove it.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.team import Team, TeamMember
from src.models.user import User
from src.services import league
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"),
                       reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def _team(pg, members: int) -> tuple[int, list[int]]:
    """A team whose members joined in list order, a minute apart; the first one owns it."""
    start = datetime.now(UTC) - timedelta(hours=1)
    async with pg() as db:
        users = [User(username=f"teammate_{i}", hashed_password="pw") for i in range(members)]
        db.add_all(users)
        await db.flush()
        team = Team(name="Rooks", owner_id=users[0].id)
        db.add(team)
        await db.flush()
        db.add_all([TeamMember(team_id=team.id, user_id=u.id, joined_at=start + timedelta(minutes=i))
                    for i, u in enumerate(users)])
        await db.commit()
        return team.id, [u.id for u in users]


async def _leave_together(pg, first: int, second: int) -> None:
    """The first leave holds its transaction open until the second is queued on a lock, then both commit."""
    async with pg() as db:
        assert await league.remove_member(db, first)

        async def other() -> None:
            async with pg() as db2:
                assert await league.remove_member(db2, second)
                await db2.commit()

        task = asyncio.create_task(other())
        try:
            assert await another_waits_on_a_lock(pg), "the second leave did not wait for the first"
        finally:
            await db.commit()
    await task


async def test_the_last_two_members_leaving_at_once_delete_the_team(pg):
    team_id, (a, b) = await _team(pg, 2)
    await _leave_together(pg, a, b)
    async with pg() as db:
        assert await db.get(Team, team_id) is None
        assert await db.scalar(select(func.count()).select_from(TeamMember)) == 0


async def test_the_owner_and_the_heir_leaving_at_once_hand_the_team_to_who_stays(pg):
    team_id, (owner, heir, stays) = await _team(pg, 3)
    await _leave_together(pg, owner, heir)
    async with pg() as db:
        team = await db.get(Team, team_id)
        assert team is not None
        assert team.owner_id == stays
        assert list(await db.scalars(select(TeamMember.user_id))) == [stays]


async def test_a_join_racing_the_last_leave_finds_the_team_gone(pg):
    """The join's insert waits for the team row the leave locked FOR UPDATE, then fails its foreign key: team_not_found."""
    team_id, (last,) = await _team(pg, 1)
    async with pg() as db:
        newcomer = User(username="newcomer", hashed_password="pw")
        db.add(newcomer)
        await db.commit()
        newcomer_id = newcomer.id

    async def join() -> str:
        async with pg() as db2:
            try:
                await league.join_team(db2, await db2.get(User, newcomer_id), team_id)
            except DomainError as exc:
                return exc.code
            return "joined"

    async with pg() as db:
        assert await league.remove_member(db, last)
        task = asyncio.create_task(join())
        try:
            assert await another_waits_on_a_lock(pg), "the join did not wait for the leave"
        finally:
            await db.commit()
    assert await task == "team_not_found"
    async with pg() as db:
        assert await db.get(Team, team_id) is None
        assert await db.scalar(select(func.count()).select_from(TeamMember)) == 0
