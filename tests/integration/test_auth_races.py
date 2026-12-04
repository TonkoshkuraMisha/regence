"""
Task 39.5 on a real PostgreSQL: a second-step code is spent once. Two sign-ins racing with the same authenticator code,
or the same recovery code, each read the user row first; the conditional UPDATE of two_factor.consume_code lets exactly
one of them pass (SQLite and mocks cannot show this race).

Task 39.18: turning it on is a compare-and-swap too. Two parallel confirmations turn it on once and the stored recovery
codes are the ones the winner returns; a setup that read "off" before a confirmation won cannot overwrite the secret
that is now on; two renewals after a key rotation (the pending secret in Redis) swap the secret once.
"""

import asyncio
import json
import os
import time
from datetime import UTC, datetime

import pytest

from src.core import secret_box, totp
from src.core.errors import DomainError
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


async def _player_in_setup(pg, name: str) -> int:
    """A player who started the setup (the secret stored) but has not confirmed it yet."""
    async with pg() as db:
        user = User(username=name, username_key=name.lower(), hashed_password="x", totp_secret_enc=secret_box.seal(SECRET))
        db.add(user)
        await db.commit()
        return user.id


async def _outcome(call) -> list[str] | str:
    try:
        return await call
    except DomainError as refused:
        return refused.code


async def _two_sessions(pg, user_id: int):
    sessions = [pg(), pg()]
    return sessions, [await db.get(User, user_id) for db in sessions]


async def test_two_parallel_confirmations_turn_it_on_once_and_keep_the_shown_codes(pg):
    for round_ in range(ROUNDS):
        user_id = await _player_in_setup(pg, f"enabler{round_}")
        code = totp.code_at(SECRET, totp.step_of(time.time()))
        sessions, users = await _two_sessions(pg, user_id)
        try:
            outcomes = await asyncio.gather(*(_outcome(two_factor.confirm_setup(db, user, code))
                                              for db, user in zip(sessions, users, strict=True)))
        finally:
            for db in sessions:
                await db.close()
        shown = [outcome for outcome in outcomes if isinstance(outcome, list)]
        assert len(shown) == 1 and "two_factor_already_on" in outcomes
        async with pg() as db:
            stored = json.loads((await db.get(User, user_id)).totp_recovery)
        assert stored == [two_factor._hash(recovery) for recovery in shown[0]]


async def test_a_setup_racing_a_confirmation_never_replaces_the_secret_that_is_on(pg):
    for round_ in range(ROUNDS):
        user_id = await _player_in_setup(pg, f"setter{round_}")
        code = totp.code_at(SECRET, totp.step_of(time.time()))
        sessions, users = await _two_sessions(pg, user_id)
        try:
            setup, confirmed = await asyncio.gather(_outcome(two_factor.begin_setup(sessions[0], users[0])),
                                                    _outcome(two_factor.confirm_setup(sessions[1], users[1], code)))
        finally:
            for db in sessions:
                await db.close()
        async with pg() as db:
            row = await db.get(User, user_id)
        if row.totp_enabled_at is not None:
            # The confirmation won: the secret its code matched stays, the setup was refused.
            assert isinstance(confirmed, list) and setup == "two_factor_already_on"
            assert secret_box.open_sealed(row.totp_secret_enc) == SECRET
        else:
            # The setup won: the confirmation checked a replaced secret and turned nothing on.
            assert confirmed == "two_factor_invalid" and isinstance(setup, dict)
            assert secret_box.open_sealed(row.totp_secret_enc) == setup["secret"]


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)")
async def test_two_parallel_renewals_after_a_key_rotation_swap_the_secret_once(pg, real_redis):
    for round_ in range(ROUNDS):
        async with pg() as db:
            # On, with a secret no key opens (SECRET_KEY rotated, task 39.7); the new secret waits in Redis.
            user = User(username=f"renewer{round_}", username_key=f"renewer{round_}", hashed_password="x",
                        totp_secret_enc="unreadable", totp_enabled_at=datetime.now(UTC),
                        totp_recovery=json.dumps([]), moderator_two_factor_at=datetime.now(UTC))
            db.add(user)
            await db.commit()
            user_id = user.id
        await real_redis.set(two_factor._pending_key(user_id), secret_box.seal(SECRET))
        code = totp.code_at(SECRET, totp.step_of(time.time()))
        sessions, users = await _two_sessions(pg, user_id)
        try:
            outcomes = await asyncio.gather(*(_outcome(two_factor.confirm_setup(db, user, code))
                                              for db, user in zip(sessions, users, strict=True)))
        finally:
            for db in sessions:
                await db.close()
        shown = [outcome for outcome in outcomes if isinstance(outcome, list)]
        assert len(shown) == 1 and "two_factor_already_on" in outcomes
        async with pg() as db:
            row = await db.get(User, user_id)
        assert secret_box.open_sealed(row.totp_secret_enc) == SECRET and row.moderator_two_factor_at is None
        assert json.loads(row.totp_recovery) == [two_factor._hash(recovery) for recovery in shown[0]]
        assert await real_redis.get(two_factor._pending_key(user_id)) is None


async def test_a_stale_setup_after_the_confirmation_is_refused_and_the_secret_stays(pg):
    """The order the race above may not hit every round: the setup's request loaded "off" before the confirmation."""
    user_id = await _player_in_setup(pg, "stale_setter")
    sessions, users = await _two_sessions(pg, user_id)
    try:
        assert isinstance(await two_factor.confirm_setup(sessions[1], users[1], totp.code_at(SECRET, totp.step_of(
            time.time()))), list)
        assert await _outcome(two_factor.begin_setup(sessions[0], users[0])) == "two_factor_already_on"
    finally:
        for db in sessions:
            await db.close()
    async with pg() as db:
        assert secret_box.open_sealed((await db.get(User, user_id)).totp_secret_enc) == SECRET


async def test_a_code_for_a_replaced_setup_turns_nothing_on(pg):
    """The confirmation's request loaded the first setup; a newer setup replaced it before the write."""
    user_id = await _player_in_setup(pg, "replaced")
    sessions, users = await _two_sessions(pg, user_id)
    try:
        await two_factor.begin_setup(sessions[0], users[0])
        refused = await _outcome(two_factor.confirm_setup(sessions[1], users[1], totp.code_at(SECRET, totp.step_of(
            time.time()))))
    finally:
        for db in sessions:
            await db.close()
    assert refused == "two_factor_invalid"
    async with pg() as db:
        assert (await db.get(User, user_id)).totp_enabled_at is None


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)")
async def test_a_disable_does_not_forget_a_renewal_confirmed_after_its_code(pg, real_redis, monkeypatch):
    """
    The disable spent a recovery code of the old setup; before it forgot the setup, a renewal was confirmed and showed
    new recovery codes. Forgetting is conditional on the secret the disable read, so the renewal stays on.
    """
    async with pg() as db:
        user = User(username="undecided", username_key="undecided", hashed_password="x", totp_secret_enc="unreadable",
                    totp_enabled_at=datetime.now(UTC), totp_recovery=json.dumps([two_factor._hash("aaaaa-bbbbb")]))
        db.add(user)
        await db.commit()
        user_id = user.id
    await real_redis.set(two_factor._pending_key(user_id), secret_box.seal(SECRET))
    sessions, users = await _two_sessions(pg, user_id)
    spend = two_factor.consume_code
    renewal: list = []

    async def spend_then_renewal_wins(db, user, code, now=None):
        spent = await spend(db, user, code, now)
        renewal.append(await two_factor.confirm_setup(sessions[1], users[1], totp.code_at(SECRET, totp.step_of(
            time.time()))))
        return spent

    monkeypatch.setattr(two_factor, "consume_code", spend_then_renewal_wins)
    try:
        refused = await _outcome(two_factor.disable(sessions[0], users[0], "aaaaa-bbbbb"))
    finally:
        for db in sessions:
            await db.close()
    assert refused == "two_factor_invalid"
    async with pg() as db:
        row = await db.get(User, user_id)
    assert row.totp_enabled_at is not None and secret_box.open_sealed(row.totp_secret_enc) == SECRET
    assert json.loads(row.totp_recovery) == [two_factor._hash(recovery) for recovery in renewal[0]]
