"""
Task 39.21 on a real PostgreSQL: setting the first guardian code unlinks the address the child bound, even when the
child confirms an address-confirmation link at the same moment. The kid-mode request loaded the player while the
address was still unbound; the link's confirmation commits the child's address meanwhile. The links are spent first and
the address is erased by a plain UPDATE of the row, so it never survives next to the code (SQLite cannot show the row
locks this relies on).
"""

import asyncio
import os

import pytest
from fastapi import HTTPException

from src.core.config import settings
from src.models.user import User
from src.services import email_links, kid_mode

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# How many times the race is run, so that both orders show up.
ROUNDS = 10
GUARDIAN_HASH = "guardian-code-hash"


async def _child_with_pending_link(pg, name: str) -> tuple[int, str]:
    """A player with no address yet and a pending link to the child's own address."""
    async with pg() as db:
        user = User(username=name, username_key=name.lower(), hashed_password="x")
        db.add(user)
        await db.commit()
        token = await email_links._issue(db, user, email_links.VERIFY, f"{name}@example.com",
                                         settings.EMAIL_VERIFY_TTL_S)
        return user.id, token


async def _set_first_code(db, user: User) -> None:
    """What POST /account/kid-mode does once the password is checked."""
    kid_mode.enable(user, GUARDIAN_HASH)
    await email_links.forget_unguarded_address(db, user)
    await db.commit()


async def _confirm(db, token: str) -> str:
    try:
        await email_links.confirm_verification(db, token)
        return "bound"
    except HTTPException as refused:
        return refused.detail["code"]


async def test_a_confirmation_committed_after_the_request_read_the_player_is_still_unlinked(pg):
    """The order the review found: the kid-mode request read "no address", then the child's link was confirmed."""
    user_id, token = await _child_with_pending_link(pg, "late")
    async with pg() as kid_request, pg() as link_request:
        user = await kid_request.get(User, user_id)
        assert user.email is None
        assert await _confirm(link_request, token) == "bound"
        await _set_first_code(kid_request, user)
    async with pg() as db:
        row = await db.get(User, user_id)
    assert row.kid_guardian_hash == GUARDIAN_HASH and row.email is None


async def test_a_parallel_confirmation_never_leaves_the_address_next_to_the_code(pg):
    for round_ in range(ROUNDS):
        user_id, token = await _child_with_pending_link(pg, f"racer{round_}")
        async with pg() as kid_request, pg() as link_request:
            user = await kid_request.get(User, user_id)
            await asyncio.gather(_set_first_code(kid_request, user), _confirm(link_request, token))
        async with pg() as db:
            row = await db.get(User, user_id)
        assert row.kid_guardian_hash == GUARDIAN_HASH and row.email is None
