"""
Club admissions on a real PostgreSQL (cold audit, task 39.20): two parallel joins of one player both answer the club (the
loser of the unique key used to end in a 500 after its rollback), and two players racing for the last place - exactly
one gets it (the club row's lock, clubs._lock_club; SQLite cannot prove either). Two clubs opened at once by a coach
one short of club_rules.MAX_CLUBS_COACHED: the limit was a count, then an insert, so both passed (found while building
custom tournaments, 10.12.2026); a gate after the count makes the race certain, the coach's row lock closes it.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.club import Club, ClubMember
from src.models.user import User
from src.services import club_rules, clubs

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def _setup(pg, students: int) -> tuple[str, list[int]]:
    async with pg() as db:
        coach = User(username="race_coach", hashed_password="pw")
        players = [User(username=f"race_kid_{i}", hashed_password="pw") for i in range(students)]
        db.add_all([coach, *players])
        await db.commit()
        club = await clubs.create(db, coach, name="Race club", about=None)
        return club["invite_code"], [p.id for p in players]


async def _join(pg, user_id: int, code: str) -> str:
    async with pg() as db:
        try:
            await clubs.join(db, await db.get(User, user_id), code)
            return "joined"
        except DomainError as refused:
            return refused.code


async def test_one_player_joining_twice_at_once_gets_the_club_both_times(pg, real_redis):
    code, (player,) = await _setup(pg, 1)
    assert await asyncio.gather(_join(pg, player, code), _join(pg, player, code)) == ["joined", "joined"]
    async with pg() as db:
        assert await db.scalar(select(func.count(ClubMember.id))) == 1


async def test_two_players_racing_for_the_last_place_one_gets_it(pg, real_redis, monkeypatch):
    monkeypatch.setattr(club_rules, "MAX_STUDENTS", 1)
    code, players = await _setup(pg, 2)
    outcomes = await asyncio.gather(*(_join(pg, player, code) for player in players))
    assert sorted(outcomes) == ["club_full", "joined"]
    async with pg() as db:
        assert await db.scalar(select(func.count(ClubMember.id))) == 1


GATE_S = 1.0


async def test_two_clubs_opened_at_once_keep_the_coachs_limit(pg, real_redis, monkeypatch):
    monkeypatch.setattr(club_rules, "MAX_CLUBS_COACHED", 1)
    async with pg() as db:
        coach = User(username="race_founder", hashed_password="pw")
        db.add(coach)
        await db.commit()
        coach_id = coach.id
    arrived: list[int] = []
    both = asyncio.Event()
    real_coached = clubs._clubs_coached

    async def counted_then_gated(db, user_id):
        found = await real_coached(db, user_id)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(clubs, "_clubs_coached", counted_then_gated)

    async def open_club(name: str) -> str:
        async with pg() as db:
            try:
                await clubs.create(db, await db.get(User, coach_id), name=name, about=None)
                return "opened"
            except DomainError as refused:
                return refused.code

    assert sorted(await asyncio.gather(open_club("First club"), open_club("Second club"))) == ["club_limit", "opened"]
    async with pg() as db:
        assert await db.scalar(select(func.count(Club.id))) == 1


async def test_a_former_childs_pending_request_joined_twice_at_once_tells_the_coach_once(pg, real_redis, monkeypatch):
    """
    Review of 39.93: a child's request waits for the guardian, kid mode is switched off, and the player joins in two tabs.
    Both read the pending row before the club lock; without the second read under the lock each confirmed it and the
    coach was told twice. A gate after the first read makes the race certain.
    """
    from src.models.social import Notification
    code, (player,) = await _setup(pg, 1)
    async with pg() as db:
        club_id = (await db.scalar(select(Club.id).where(Club.invite_code == code)))
        db.add(ClubMember(club_id=club_id, user_id=player, pending_guardian=True))
        await db.commit()

    arrived: list[int] = []
    both = asyncio.Event()
    real = clubs._member

    async def gated(db, club_id, user_id):
        found = await real(db, club_id, user_id)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(clubs, "_member", gated)
    assert await asyncio.gather(_join(pg, player, code), _join(pg, player, code)) == ["joined", "joined"]
    async with pg() as db:
        member = await db.scalar(select(ClubMember).where(ClubMember.user_id == player))
        told = await db.scalar(select(func.count(Notification.id)).where(Notification.kind == "club_joined"))
    assert member is not None and member.pending_guardian is False and told == 1


async def test_a_child_withdrawing_while_the_guardian_confirms_gets_club_not_found(pg, real_redis, monkeypatch):
    """
    Task 39.98: confirm_guardian read the pending membership before the club lock and never again. The child withdrew
    the request (leave, no club lock) in between, so the confirmation updated a deleted row: StaleDataError, a 500 for
    the guardian. The membership is now read again under the lock, FOR UPDATE: a withdrawal that came first is seen as
    club_not_found, the link is spent and the coach is told nothing.
    """
    from datetime import UTC, datetime, timedelta

    from src.models.email_token import EmailToken
    from src.models.social import Notification
    from src.services import email_links

    code, (child,) = await _setup(pg, 1)
    async with pg() as db:
        club_id = await db.scalar(select(Club.id).where(Club.invite_code == code))
        db.add(ClubMember(club_id=club_id, user_id=child, pending_guardian=True))
        db.add(EmailToken(user_id=child, purpose=email_links.CLUB, token_hash=email_links._hash("guardian-link"),
                          email="guardian@example.com", subject_id=club_id,
                          expires_at=datetime.now(UTC) + timedelta(days=1)))
        await db.commit()

    real_lock = clubs._lock_club
    withdrew: list[int] = []

    async def child_withdraws_first(db, locked_club_id):
        if not withdrew:                      # the child's tab, while the guardian's request is between read and lock
            withdrew.append(1)
            async with pg() as other:
                await clubs.leave(other, await other.get(User, child), locked_club_id)
        await real_lock(db, locked_club_id)

    monkeypatch.setattr(clubs, "_lock_club", child_withdraws_first)
    async with pg() as db:
        with pytest.raises(DomainError) as refused:
            await clubs.confirm_guardian(db, "guardian-link")
    assert refused.value.code == "club_not_found"
    async with pg() as db:
        assert await db.scalar(select(ClubMember.id).where(ClubMember.user_id == child)) is None
        assert await db.scalar(select(EmailToken.used_at).where(EmailToken.user_id == child)) is not None
        assert await db.scalar(select(func.count(Notification.id)).where(Notification.kind == "club_joined")) == 0
