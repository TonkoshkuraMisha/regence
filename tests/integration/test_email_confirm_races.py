"""
Task 39.227 on a real PostgreSQL: two players confirm the same address at once. Each holds only their own row, so both
pass the "is the address free" check; the unique users.email key refuses the second commit. The second player is
answered 409 email_taken (before, the IntegrityError escaped as a 500), and their link is not spent.
"""

import asyncio
import os

import pytest
from sqlalchemy import select

from src.core.errors import ApiError
from src.models.email_token import EmailToken
from src.models.user import User
from src.services import email_links, mailer
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

ADDRESS = "shared@example.org"


async def test_the_second_of_two_parallel_confirmations_of_one_address_is_told_it_is_taken(pg, monkeypatch):
    letters: list[str] = []

    async def capture(to: str, subject: str, body: str) -> None:
        letters.append(body)

    monkeypatch.setattr(mailer, "send", capture)
    async with pg() as setup:
        first = User(username="first", username_key="first", hashed_password="x")
        second = User(username="second", username_key="second", hashed_password="x")
        setup.add_all([first, second])
        await setup.commit()
        first_id, second_id = first.id, second.id
    async with pg() as db:
        await email_links.request_verification(db, await db.get(User, second_id), ADDRESS, "en")
    token = letters[0].split("token=")[1].split()[0]

    async with pg() as first_db, pg() as second_db:
        held = await first_db.get(User, first_id)
        held.email = ADDRESS                      # the first confirmation, written and not yet committed
        await first_db.flush()
        confirming = asyncio.create_task(email_links.confirm_verification(second_db, token))
        try:
            assert await another_waits_on_a_lock(pg)   # the second commit queues on the unique key
        finally:
            await first_db.commit()
        with pytest.raises(ApiError) as refused:
            await confirming
    assert (refused.value.status_code, refused.value.code) == (409, "email_taken")
    async with pg() as check:
        assert (await check.get(User, first_id)).email == ADDRESS
        assert (await check.get(User, second_id)).email is None
        link = await check.scalar(select(EmailToken).where(EmailToken.user_id == second_id))
        assert link.used_at is None                # rolled back with the refusal: not spent
