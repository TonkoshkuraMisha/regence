"""
Club admissions on a real PostgreSQL (cold audit, task 39.20): two parallel joins of one player both answer the club (the
loser of the unique key used to end in a 500 after its rollback), and two players racing for the last place - exactly
one gets it (the club row's lock, clubs._lock_club; SQLite cannot prove either).
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.club import ClubMember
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
