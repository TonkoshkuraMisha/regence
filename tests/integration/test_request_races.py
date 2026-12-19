"""
One player's open requests filed twice at once, on a real PostgreSQL (task 39.98, cold audit 18.12). 39.93 serialized
moderation.report; its neighbours still checked "no open request" and then added one, so a double click or two tabs
opened two: a translation suggestion, an appeal of the fair-play flag, an appeal of a decision, a report on a text and a
sponsor claim. Each now takes the same advisory lock on the player (REQUEST_LOCK_NAMESPACE) before its check.

A gate holds each caller after its check of the reports table found nothing, until the other caller has passed it too
(up to GATE_S): without the lock both insert, with it the second waits before its check and finds the first request.
SQLite has no advisory locks and one writer, so only these tests prove it.
"""

import asyncio
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.errors import DomainError
from src.models.moderation import Report
from src.models.team import Team
from src.models.user import User
from src.services import moderation, sponsors

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0

Filing = Callable[[AsyncSession, User], Awaitable[object]]


async def _twice(pg, monkeypatch, user_id: int, file: Filing) -> list[str]:
    """Runs file(db, user) in two sessions at once, each held after its empty check of the reports table."""
    arrived: list[int] = []
    both = asyncio.Event()

    async def once() -> str:
        async with pg() as db:
            plain = db.scalar

            async def gated(statement, *args, **kwargs):
                found = await plain(statement, *args, **kwargs)
                if "reports" in str(statement) and found is None:
                    arrived.append(1)
                    if len(arrived) >= 2:
                        both.set()
                    try:
                        await asyncio.wait_for(both.wait(), GATE_S)
                    except TimeoutError:
                        pass
                return found

            monkeypatch.setattr(db, "scalar", gated)
            try:
                await file(db, await db.get(User, user_id))
                return "ok"
            except DomainError as refused:
                return refused.code

    return sorted(await asyncio.gather(once(), once()))


async def _user(pg, name: str, **fields) -> int:
    async with pg() as db:
        user = User(username=name, hashed_password="x", **fields)
        db.add(user)
        await db.commit()
        return user.id


async def _open(pg, user_id: int, kind: str) -> int:
    async with pg() as db:
        return int(
            await db.scalar(
                select(func.count())
                .select_from(Report)
                .where(Report.reporter_id == user_id, Report.kind == kind, Report.status == "open")
            )
            or 0
        )


async def test_two_translation_suggestions_for_one_key_at_once_open_one(pg, monkeypatch):
    helper = await _user(pg, "rq_helper", translation_helper=True)

    async def suggest(db, user):
        await moderation.suggest_translation(db, user, "uk", "board.title", "Old", "New", None)

    assert await _twice(pg, monkeypatch, helper, suggest) == ["ok", "report_duplicate"]
    assert await _open(pg, helper, "translation") == 1


async def test_two_flag_appeals_at_once_open_one(pg, monkeypatch):
    flagged = await _user(pg, "rq_flagged", is_cheater=True)

    async def appeal(db, user):
        await moderation.appeal(db, user, "I played fair")

    assert await _twice(pg, monkeypatch, flagged, appeal) == ["ok", "report_duplicate"]
    assert await _open(pg, flagged, "appeal") == 1


async def test_two_appeals_of_one_decision_at_once_open_one(pg, monkeypatch):
    player = await _user(pg, "rq_warned")
    async with pg() as db:
        decision = Report(
            kind="player",
            reporter_id=None,
            target_id=player,
            reason="abuse",
            status="resolved",
            action="warn",
            resolved_at=datetime.now(UTC),
        )
        db.add(decision)
        await db.commit()
        decision_id = decision.id

    async def appeal(db, user):
        await moderation.decision_appeal(db, user, decision_id, "Not me")

    assert await _twice(pg, monkeypatch, player, appeal) == ["ok", "report_duplicate"]
    assert await _open(pg, player, moderation.DECISION_APPEAL) == 1


async def test_two_reports_on_one_text_at_once_open_one(pg, monkeypatch):
    reporter = await _user(pg, "rq_reporter")
    owner = await _user(pg, "rq_owner")
    async with pg() as db:
        team = Team(name="Rude name", owner_id=owner)
        db.add(team)
        await db.commit()
        subject = f"team:{team.id}"

    async def report(db, user):
        await moderation.report_text(db, user, subject, "abuse")

    assert await _twice(pg, monkeypatch, reporter, report) == ["ok", "report_duplicate"]
    assert await _open(pg, reporter, "content") == 1


async def test_two_sponsor_claims_at_once_open_one(pg, monkeypatch):
    monkeypatch.setattr(settings, "SUPPORT_METHODS", [{"kind": "patreon", "url": "https://www.patreon.com/regence"}])
    supporter = await _user(pg, "rq_supporter")

    async def claim(db, user):
        await sponsors.claim(db, user, "patreon", "supporter #42")

    assert await _twice(pg, monkeypatch, supporter, claim) == ["ok", "report_duplicate"]
    assert await _open(pg, supporter, sponsors.CLAIM_KIND) == 1
