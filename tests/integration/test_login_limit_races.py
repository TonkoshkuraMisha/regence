"""
Task 39.6 on a real Redis: the failed-attempt limit holds under parallel guesses. The attempt is counted before the slow
password check (FailedAttemptGuard), so of 50 guesses racing at once at most `limit` reach the check; a successful
check gives its attempt back. The old read-then-record let every parallel request past "not reached yet". The two-step
endpoints (src/api/two_factor.py) take the same guard: 50 parallel wrong codes or passwords reach the check at most
`limit` times there too.
"""

import asyncio
import os

import pytest
from fastapi import HTTPException

from src.api import two_factor as two_factor_api
from src.api.rate_limit import FailedAttemptGuard
from src.core.config import settings
from src.core.errors import DomainError
from src.models.user import User

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

LIMIT = 10
WINDOW_S = 900


async def _guess(checked: list[int], index: int, correct: bool = False) -> str:
    try:
        async with FailedAttemptGuard("login_failures", "account:race", LIMIT, WINDOW_S, "account_login_locked") as attempt:
            checked.append(index)
            await asyncio.sleep(0.05)  # a slow password hash: every guess is in flight at the same time
            if not correct:
                attempt.failed()
                return "wrong"
            return "ok"
    except HTTPException as refused:
        return refused.detail["code"]


async def test_fifty_parallel_guesses_reach_the_check_at_most_limit_times(real_redis):
    checked: list[int] = []
    outcomes = await asyncio.gather(*(_guess(checked, i) for i in range(50)))
    assert len(checked) == LIMIT
    assert outcomes.count("wrong") == LIMIT and outcomes.count("account_login_locked") == 50 - LIMIT


async def test_successful_checks_give_their_attempt_back(real_redis):
    checked: list[int] = []
    # Thirty sign-ins one after another (more than `limit` at the same instant would wait for a free slot).
    assert [await _guess(checked, i, correct=True) for i in range(30)] == ["ok"] * 30
    # Nothing stayed counted: ten wrong guesses still fit afterwards.
    assert (await asyncio.gather(*(_guess(checked, i) for i in range(LIMIT)))) == ["wrong"] * LIMIT


def _two_step_user() -> User:
    return User(id=1, username="Racer", username_key="racer", hashed_password="x")


async def _refusal(call) -> str:
    try:
        await call
    except HTTPException as refused:
        return refused.detail["code"]
    return "ok"


async def test_fifty_parallel_wrong_codes_at_enable_reach_the_check_at_most_limit_times(real_redis, monkeypatch):
    checked: list[str] = []

    async def slow_wrong_code(db, user, code):
        checked.append(code)
        await asyncio.sleep(0.05)  # every request is in flight at the same time
        raise DomainError("two_factor_invalid")

    async def no_reads(db):
        return None

    monkeypatch.setattr(two_factor_api.two_factor, "confirm_setup", slow_wrong_code)
    monkeypatch.setattr(two_factor_api, "end_reads", no_reads)
    user = _two_step_user()
    outcomes = await asyncio.gather(*(
        _refusal(two_factor_api.enable(two_factor_api.CodeIn(code=f"{i:06d}"), None, None, user, None))
        for i in range(50)))
    limit = settings.RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT
    assert len(checked) == limit
    assert outcomes.count("two_factor_invalid") == limit
    assert outcomes.count("too_many_password_attempts") == 50 - limit


async def test_fifty_parallel_wrong_passwords_at_disable_reach_the_check_at_most_limit_times(real_redis, monkeypatch):
    checked: list[str] = []

    async def slow_wrong_password(password, hashed):
        checked.append(password)
        await asyncio.sleep(0.05)
        return False

    async def no_reads(db):
        return None

    monkeypatch.setattr(two_factor_api, "check_password", slow_wrong_password)
    monkeypatch.setattr(two_factor_api, "end_reads", no_reads)
    user = _two_step_user()
    payload = two_factor_api.DisableIn(password="guess", code="000000")
    outcomes = await asyncio.gather(*(_refusal(two_factor_api.disable(payload, user, None)) for _ in range(50)))
    limit = settings.RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT
    assert len(checked) == limit
    assert outcomes.count("wrong_current_password") == limit
    assert outcomes.count("too_many_password_attempts") == 50 - limit
