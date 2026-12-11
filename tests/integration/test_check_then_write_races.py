"""
Four "check, then write" limits on a real PostgreSQL (task 39.57, cold audit 09.12): each is driven by two calls at
once, and exactly one of them may pass.

- a correspondence challenge: the per-author cap, one waiting challenge per addressee and the active-game limit of the
  author when two of their challenges are accepted at once (the players' row locks, correspondence._lock_players, and
  the unique index uq_correspondence_challenges_pair);
- the automatic review request: two games of one player ending together open one (ON CONFLICT on
  uq_reports_open_cheat_review);
- a career stage: two tabs start one tournament of a branch (the owner's row lock in tournaments.create_tournament);
- a team name: "Rooks" and "rooks" at once give one team (the unique index uq_teams_name_lower).

A gate makes each race certain: the first call of each task waits (up to GATE_S) at a check until the other task has
reached it too. With the lock the second task is held before the gate, so the first waits it out alone and commits;
without it both read the old state. SQLite enforces neither FOR UPDATE nor these races, so only these tests prove them.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.correspondence import CorrespondenceChallenge, CorrespondenceGame
from src.models.moderation import Report
from src.models.team import Team
from src.models.tournament import Tournament
from src.models.user import User
from src.services import correspondence, league, moderation, tournaments
from src.services import correspondence_rules as rules

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0
BRANCH = ("career:a", "career:b")


def _gate(monkeypatch, module, name: str) -> asyncio.Event:
    """Holds the first call of each of two tasks to module.name until both have made it (or GATE_S passed)."""
    seen: set[asyncio.Task] = set()
    both = asyncio.Event()
    original = getattr(module, name)

    async def gated(*args, **kwargs):
        task = asyncio.current_task()
        if task is not None and task not in seen and len(seen) < 2:
            seen.add(task)
            if len(seen) == 2:
                both.set()
            try:
                await asyncio.wait_for(both.wait(), GATE_S)
            except TimeoutError:
                pass
        return await original(*args, **kwargs)

    monkeypatch.setattr(module, name, gated)
    return both


async def _users(pg, *names: str) -> list[int]:
    async with pg() as db:
        users = [User(username=name, hashed_password="pw") for name in names]
        db.add_all(users)
        await db.commit()
        return [u.id for u in users]


async def _as(pg, user_id: int, call):
    """Runs call(db, user) in its own session and connection; returns the error code of a refusal, or None."""
    async with pg() as db:
        user = await db.get(User, user_id)
        try:
            await call(db, user)
        except DomainError as error:
            return error.code
    return None


async def _count(pg, query) -> int:
    async with pg() as db:
        return int(await db.scalar(query) or 0)


# --- correspondence -----------------------------------------------------------------------------------------------

async def test_two_challenges_to_one_addressee_at_once_give_one(pg, monkeypatch):
    author, target = await _users(pg, "cas_author", "cas_target")
    _gate(monkeypatch, correspondence, "_ensure_room")

    async def challenge(db, user):
        await correspondence.create_challenge(db, user, opponent="cas_target", days=3, color="random")

    codes = await asyncio.gather(_as(pg, author, challenge), _as(pg, author, challenge))
    assert sorted(codes, key=str) == [None, "correspondence_challenge_pending"]
    assert await _count(pg, select(func.count()).select_from(CorrespondenceChallenge)
                        .where(CorrespondenceChallenge.to_id == target)) == 1


async def test_two_open_challenges_at_the_cap_give_one(pg, monkeypatch):
    [author] = await _users(pg, "cas_author")
    monkeypatch.setattr(rules, "MAX_PENDING_CHALLENGES", 1)
    _gate(monkeypatch, correspondence, "_ensure_room")

    async def challenge(db, user):
        await correspondence.create_challenge(db, user, opponent=None, days=3, color="random")

    codes = await asyncio.gather(_as(pg, author, challenge), _as(pg, author, challenge))
    assert sorted(codes, key=str) == [None, "correspondence_challenge_limit"]
    assert await _count(pg, select(func.count()).select_from(CorrespondenceChallenge)) == 1


async def test_two_challenges_of_one_author_accepted_at_once_keep_the_game_limit(pg, monkeypatch):
    author, first, second = await _users(pg, "cas_author", "cas_first", "cas_second")
    monkeypatch.setattr(rules, "MAX_ACTIVE_GAMES", 1)
    async with pg() as db:
        challenges = [CorrespondenceChallenge(from_id=author, to_id=None, days_per_move=3, color="random")
                      for _ in range(2)]
        db.add_all(challenges)
        await db.commit()
        ids = [c.id for c in challenges]
    _gate(monkeypatch, correspondence, "_ensure_room")

    def accept(challenge_id: int):
        async def call(db, user):
            await correspondence.accept(db, user, challenge_id)
        return call

    codes = await asyncio.gather(_as(pg, first, accept(ids[0])), _as(pg, second, accept(ids[1])))
    assert sorted(codes, key=str) == [None, "correspondence_game_limit"]
    assert await _count(pg, select(func.count()).select_from(CorrespondenceGame)) == 1


# --- moderation ---------------------------------------------------------------------------------------------------

async def test_two_games_ending_together_open_one_review_request(pg):
    [player] = await _users(pg, "cas_suspect")

    async def flag(db, user):
        await moderation.flag_for_review(db, user, None)
        await asyncio.sleep(0.2)          # both transactions are open together before either commits
        await db.commit()

    codes = await asyncio.gather(_as(pg, player, flag), _as(pg, player, flag))
    assert codes == [None, None]
    assert await _count(pg, select(func.count()).select_from(Report).where(
        Report.target_id == player, Report.kind == "cheat_review", Report.status == "open")) == 1


# --- tournaments --------------------------------------------------------------------------------------------------

async def test_two_tabs_start_one_tournament_of_a_career_branch(pg, monkeypatch):
    [owner] = await _users(pg, "cas_owner")
    _gate(monkeypatch, tournaments, "active_in_branch")
    specs = [tournaments.ParticipantSpec("bot", key) for key in ("morphy", "philidor", "staunton")]

    async def start(db, user):
        await tournaments.create_tournament(db, user, "round_robin", 4, specs, 300_000, 0,
                                            career_stage=BRANCH[0], progress_branch=BRANCH)

    codes = await asyncio.gather(_as(pg, owner, start), _as(pg, owner, start))
    assert sorted(codes, key=str) == [None, "tournament_active_exists"]
    assert await _count(pg, select(func.count()).select_from(Tournament).where(Tournament.owner_id == owner)) == 1


# --- teams --------------------------------------------------------------------------------------------------------

async def test_one_name_in_two_cases_at_once_gives_one_team(pg, monkeypatch):
    first, second = await _users(pg, "cas_captain1", "cas_captain2")
    _gate(monkeypatch, league, "team_of")

    def create(name: str):
        async def call(db, user):
            await league.create_team(db, user, name)
        return call

    codes = await asyncio.gather(_as(pg, first, create("Rooks")), _as(pg, second, create("rooks")))
    assert sorted(codes, key=str) == [None, "team_name_taken"]
    assert await _count(pg, select(func.count()).select_from(Team)) == 1
