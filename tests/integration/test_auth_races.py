"""
Task 39.5 on a real PostgreSQL: a second-step code is spent once. Two sign-ins racing with the same authenticator code,
or the same recovery code, each read the user row first; the conditional UPDATE of two_factor.consume_code lets exactly
one of them pass (SQLite and mocks cannot show this race).
"""

import asyncio
import json
import os
import time

import pytest

from src.core import secret_box, totp
from src.models.user import User
from src.services import two_factor

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

SECRET = "JBSWY3DPEHPK3PXP"
# How many times each race is run, so that both interleavings show up.
ROUNDS = 10


async def _player(pg, name: str, recovery: list[str]) -> int:
    async with pg() as db:
        user = User(username=name, username_key=name.lower(), hashed_password="x",
                    totp_secret_enc=secret_box.seal(SECRET), totp_enabled_at=None, totp_last_step=None,
                    totp_recovery=json.dumps([two_factor._hash(code) for code in recovery]))
        db.add(user)
        await db.commit()
        return user.id


async def _race(pg, user_id: int, code: str) -> list[bool]:
    """Two sessions read the player, then both try the same code at once."""
    sessions = [pg(), pg()]
    users = [await db.get(User, user_id) for db in sessions]
    try:
        return list(await asyncio.gather(*(two_factor.consume_code(db, user, code) for db, user in zip(sessions, users,
                                                                                                         strict=True))))
    finally:
        for db in sessions:
            await db.close()


async def test_one_authenticator_code_passes_once(pg):
    for round_ in range(ROUNDS):
        user_id = await _player(pg, f"racer{round_}", [])
        code = totp.code_at(SECRET, totp.step_of(time.time()))
        assert sorted(await _race(pg, user_id, code)) == [False, True]


async def test_one_recovery_code_is_spent_once(pg):
    for round_ in range(ROUNDS):
        user_id = await _player(pg, f"saver{round_}", ["aaaaa-bbbbb", "ccccc-ddddd"])
        assert sorted(await _race(pg, user_id, "aaaaa-bbbbb")) == [False, True]
        async with pg() as db:
            left = json.loads((await db.get(User, user_id)).totp_recovery)
        assert left == [two_factor._hash("ccccc-ddddd")]


async def test_two_different_recovery_codes_at_once_both_pass(pg):
    """The compare-and-swap retries: spending one code does not make a parallel, different code fail."""
    user_id = await _player(pg, "twins", ["aaaaa-bbbbb", "ccccc-ddddd"])
    sessions = [pg(), pg()]
    users = [await db.get(User, user_id) for db in sessions]
    try:
        results = await asyncio.gather(two_factor.consume_code(sessions[0], users[0], "aaaaa-bbbbb"),
                                       two_factor.consume_code(sessions[1], users[1], "ccccc-ddddd"))
    finally:
        for db in sessions:
            await db.close()
    assert results == [True, True]
    async with pg() as db:
        assert json.loads((await db.get(User, user_id)).totp_recovery) == []
