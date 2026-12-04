"""
One-time e-mail links on a real PostgreSQL (review of #532): two parallel uses of the same link - only one succeeds.
The link is spent by one conditional UPDATE (email_links._consume), which SQLite cannot prove: here two sessions on two
connections race for the row.
"""

import asyncio
import os

import pytest
from sqlalchemy import select

from src.core.errors import ApiError
from src.core.security import get_password_hash, verify_password
from src.models.user import User
from src.services import email_links, kid_mode, mailer

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def test_a_guardian_link_used_twice_at_once_sets_one_code(pg, monkeypatch):
    letters: list[str] = []

    async def capture(to: str, subject: str, body: str) -> None:
        letters.append(body)

    monkeypatch.setattr(mailer, "send", capture)
    async with pg() as db:
        kid = User(username="race_kid", hashed_password="pw", email="parent@example.org")
        kid_mode.enable(kid, get_password_hash("4711"))
        db.add(kid)
        await db.commit()
        await email_links.request_guardian_code(db, kid, None)
    token = letters[0].split("token=")[1].split()[0]

    async def use(code: str) -> str:
        async with pg() as db:
            try:
                await email_links.confirm_guardian_code(db, token, code)
                return code
            except ApiError as refused:
                return refused.code

    outcomes = await asyncio.gather(use("1111"), use("2222"))
    assert outcomes.count("email_link_invalid") == 1
    won = next(o for o in outcomes if o != "email_link_invalid")
    async with pg() as db:
        kid = await db.scalar(select(User).where(User.username == "race_kid"))
        assert verify_password(won, kid.kid_guardian_hash)
