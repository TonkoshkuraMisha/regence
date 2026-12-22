"""
Task 39.121 on a real PostgreSQL: two sign-ups racing for one Google account or one address. The unique keys decide
(oauth_identities' one Google account - one player, users.email), and the refusal names the key that was met -
oauth_already_registered or email_taken - where every unique key used to answer username_taken.
"""

import asyncio
import json
import os

import pytest

from src.core.errors import ApiError, DomainError
from src.schemas.user import AccountFields
from src.services import google_oauth, registration
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

ADDRESS = "ann@example.org"


def _fields(username: str) -> AccountFields:
    return AccountFields(username=username, accept_terms=True)


async def test_the_second_link_of_one_google_account_waits_and_is_told_to_sign_in(pg):
    async with pg() as first_db, pg() as second_db:
        first = await registration.create_account(first_db, _fields("annie"), "x")
        await google_oauth.link(first_db, first, {"sub": "g-1"})            # written, not committed: holds the key
        second = await registration.create_account(second_db, _fields("annie2"), "x")
        linking = asyncio.create_task(google_oauth.link(second_db, second, {"sub": "g-1"}))
        try:
            assert await another_waits_on_a_lock(pg)
        finally:
            await first_db.commit()
        with pytest.raises(DomainError) as refused:
            await linking
        assert refused.value.payload["code"] == "oauth_already_registered"


async def test_the_second_account_with_one_address_waits_and_is_told_email_taken(pg):
    async with pg() as first_db, pg() as second_db:
        await registration.create_account(first_db, _fields("annie"), "x", ADDRESS)   # written, not committed
        creating = asyncio.create_task(registration.create_account(second_db, _fields("annie2"), "x", ADDRESS))
        try:
            assert await another_waits_on_a_lock(pg)
        finally:
            await first_db.commit()
        with pytest.raises(ApiError) as refused:
            await creating
        assert refused.value.code == "email_taken"


async def test_a_second_tab_meeting_its_google_address_learns_the_account_has_its_player(pg, real_redis):
    """Review of 39.121: both tabs carry Google's address, so the second meets the first's address before the Google key;
    the route then asks already_registered, which must see the first tab's committed Google identity."""
    token = "second-tab"
    await real_redis.set(google_oauth._SIGNUP + token,
                         json.dumps({"sub": "g-1", "email": ADDRESS, "username": "Ann", "next": "/"}))
    async with pg() as first_db, pg() as second_db:
        first = await registration.create_account(first_db, _fields("annie"), "x", ADDRESS)
        await google_oauth.link(first_db, first, {"sub": "g-1"})
        creating = asyncio.create_task(registration.create_account(second_db, _fields("annie2"), "x", ADDRESS))
        try:
            assert await another_waits_on_a_lock(pg)
        finally:
            await first_db.commit()
        with pytest.raises(ApiError) as refused:
            await creating
        assert refused.value.code == "email_taken"
        assert await google_oauth.already_registered(second_db, token)
