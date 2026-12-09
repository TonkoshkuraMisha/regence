"""
Two moderators deciding one request at the same moment, on a real PostgreSQL (task 45.16, the second cold pass:
"resolve without a lock"). moderation.resolve read the request, checked that it is still open and applied the decision
- two moderators at once both passed the check, so a cheater mark compensated the victims and notified everyone twice
and the audit log had two decisions for one request. The request row is locked first now: the second waits and finds
it closed. SQLite does not enforce FOR UPDATE, so only this test proves it. A gate holds each caller after the check
until the other has passed it too (up to GATE_S): without the lock both get there.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.moderation import ModerationLogEntry, Report
from src.models.user import User
from src.services import moderation, rating_ledger
from tests.moderators import ACTING_MODERATOR

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


async def test_two_moderators_deciding_one_request_apply_it_once(pg, monkeypatch):
    async with pg() as db:
        first = User(username="mod_first", hashed_password="x", **ACTING_MODERATOR)
        second = User(username="mod_second", hashed_password="x", **ACTING_MODERATOR)
        suspect = User(username="suspect", hashed_password="x")
        db.add_all([first, second, suspect])
        await db.commit()
        item = Report(kind="cheat_review", reporter_id=None, target_id=suspect.id, reason="auto")
        db.add(item)
        await db.commit()
        report_id, moderators = item.id, (first.id, second.id)

    arrived: list[int] = []
    both = asyncio.Event()
    real = rating_ledger.compensate_cheater_victims

    async def gated(db, cheater_id):
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return await real(db, cheater_id)

    monkeypatch.setattr(rating_ledger, "compensate_cheater_victims", gated)

    async def decide(moderator_id: int) -> str:
        async with pg() as db:
            try:
                await moderation.resolve(db, await db.get(User, moderator_id), report_id, "mark_cheater", "engine")
                return "ok"
            except DomainError as refused:
                return refused.code

    outcomes = await asyncio.gather(*(decide(moderator_id) for moderator_id in moderators))
    assert sorted(outcomes) == ["ok", "report_not_found"]
    async with pg() as db:
        decisions = await db.scalar(select(func.count()).select_from(ModerationLogEntry)
                                    .where(ModerationLogEntry.report_id == report_id))
    assert decisions == 1
