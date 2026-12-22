"""
Task 39.117 on a real PostgreSQL and Redis: Google is linked to a player by the confirmed address under the player's row
(FOR NO KEY UPDATE). The owner taking the address back holds that row, so a sign-in with the intruder's Google account
racing it waits, reads the address again and links nothing - before, the link's insert took only a key-share lock, went
through, and outlived the owner's change.
"""

import asyncio
import os

import pytest
from sqlalchemy import select

from src.models.oauth import OAuthIdentity
from src.models.user import User
from src.services import google_oauth
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL") or not os.getenv("TEST_REDIS_URL"),
                       reason="TEST_DATABASE_URL and TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

INTRUDER = "thief@example.org"


async def test_a_google_sign_in_racing_the_owner_taking_the_address_back_links_nothing(pg, real_redis):
    async with pg() as setup:
        player = User(username="ann", username_key="ann", hashed_password="x", email=INTRUDER)
        setup.add(player)
        await setup.commit()
        player_id = player.id
    claims = {"sub": "g-intruder", "email": INTRUDER, "email_verified": True, "given_name": "Ann"}
    async with pg() as owner_db, pg() as google_db:
        held = await owner_db.scalar(select(User).where(User.id == player_id).with_for_update(key_share=True))
        held.email = "owner@example.org"                    # the owner takes the address back, holding the row
        await owner_db.flush()
        signing_in = asyncio.create_task(google_oauth.resolve(google_db, claims, "/"))
        try:
            assert await another_waits_on_a_lock(pg)
        finally:
            await google_oauth.forget_identities(owner_db, player_id)
            await owner_db.commit()
        outcome = await signing_in
    assert outcome.user is None and outcome.signup_token         # the address matches nobody now: a new sign-up
    async with pg() as check:
        assert (await check.execute(select(OAuthIdentity))).scalars().all() == []
