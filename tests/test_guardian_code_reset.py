"""
A forgotten guardian code (task 41.11): a letter with a one-time link goes only to the account's confirmed address, the
guardian's (an address typed by the child is ignored). Without one the request is refused (task 39.21, owner decision of
04.12.2026 replacing P5: a typed address let the child mail the link to themselves) and the owner resets the code
(scripts/reset_guardian_code.py). The link sets a new code, kid mode stays on, the old code stops working; a used,
expired or re-addressed link is refused.
"""

import importlib.util
import re
from datetime import timedelta
from pathlib import Path

import pytest

from src.core.security import get_password_hash
from src.services import email_links, kid_mode, mailer

# The owner's reset script, loaded by path: scripts/ is not a package.
RESET_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reset_guardian_code.py"
FORGOT = "/api/v1/account/guardian-code/forgot"
CONFIRM = "/api/v1/account/guardian-code/confirm"
KID_MODE = "/api/v1/account/kid-mode"
OLD_CODE = "4711"
NEW_CODE = "9090"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def letters(monkeypatch):
    sent: list[tuple[str, str, str]] = []

    async def capture(to: str, subject: str, body: str) -> None:
        sent.append((to, subject, body))

    monkeypatch.setattr(mailer, "send", capture)
    return sent


async def _kid(db_session, user, email: str | None = "parent@example.org", code: str | None = OLD_CODE) -> None:
    kid_mode.enable(user, get_password_hash(code) if code else None)
    user.email = email
    await db_session.commit()


def _token(letter: tuple[str, str, str]) -> str:
    return re.search(r"token=([\w-]+)", letter[2]).group(1)


def _turn_off(client, token: str, code: str):
    return client.post(KID_MODE, json={"enabled": False, "guardian_code": code}, headers=_auth(token))


async def test_the_letter_goes_to_the_bound_address_and_sets_a_new_code(client, db_session, letters, token_user_1,
                                                                        test_user_1):
    await _kid(db_session, test_user_1)
    # A child typing their own address does not redirect the letter: the bound address is the guardian's (task 39.2).
    asked = client.post(FORGOT, json={"email": "kid@example.org"}, headers=_auth(token_user_1))
    assert asked.status_code == 202 and asked.json() == {"email": "pa***@example.org"}
    to, subject, body = letters[0]
    assert to == "parent@example.org" and "player1" in subject and "/guardian-code?token=" in body

    done = client.post(CONFIRM, json={"token": _token(letters[0]), "new_code": NEW_CODE})
    assert done.status_code == 200 and done.json() == {"username": "player1"}
    await db_session.refresh(test_user_1)
    assert test_user_1.kid_mode and test_user_1.email == "parent@example.org"

    again = client.post(CONFIRM, json={"token": _token(letters[0]), "new_code": "1234"})
    assert again.status_code == 400 and again.json()["detail"]["code"] == "email_link_invalid"
    assert _turn_off(client, token_user_1, OLD_CODE).json()["detail"]["code"] == "guardian_code_wrong"
    assert _turn_off(client, token_user_1, NEW_CODE).status_code == 200


async def test_without_a_bound_address_a_typed_one_is_refused(client, db_session, letters, token_user_1, test_user_1):
    """Task 39.21 (P0): the child, signed in on their own account, types their own address - no letter goes anywhere."""
    await _kid(db_session, test_user_1, email=None)
    for body in ({}, {"email": "kid@example.org"}):
        refused = client.post(FORGOT, json=body, headers=_auth(token_user_1))
        assert refused.status_code == 409 and refused.json()["detail"]["code"] == "guardian_email_required"
    assert letters == []


async def test_a_letter_to_a_typed_address_from_before_the_fix_binds_nothing(client, db_session, letters, token_user_1,
                                                                              test_user_1):
    """A link mailed to a typed address before task 39.21 (still within its hour) neither binds it nor sets a code."""
    await _kid(db_session, test_user_1, email=None)
    token = await email_links._issue(db_session, test_user_1, email_links.GUARDIAN, "kid@example.org", 3600)
    old = client.post(CONFIRM, json={"token": token, "new_code": NEW_CODE})
    assert old.status_code == 400 and old.json()["detail"]["code"] == "email_link_invalid"
    await db_session.refresh(test_user_1)
    assert test_user_1.email is None
    assert _turn_off(client, token_user_1, OLD_CODE).status_code == 200


async def test_refusals_before_any_letter(client, db_session, letters, token_user_1, test_user_1):
    await _kid(db_session, test_user_1, email=None, code=None)
    no_code = client.post(FORGOT, json={}, headers=_auth(token_user_1))
    assert no_code.status_code == 409 and no_code.json()["detail"]["code"] == "guardian_code_not_set"
    assert letters == []


async def test_the_owner_resets_a_code_of_an_account_without_an_address(client, db_session, token_user_1, test_user_1,
                                                                         monkeypatch):
    await _kid(db_session, test_user_1, email=None)
    spec = importlib.util.spec_from_file_location("reset_guardian_code", RESET_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from src.db.session import make_session_factory
    monkeypatch.setattr("src.db.session.AsyncSessionLocal",
                        make_session_factory(db_session.bind))
    await module.main("player1", NEW_CODE)
    await db_session.refresh(test_user_1)
    from sqlalchemy import select as _select

    from src.models.moderation import ModerationLogEntry
    logged = (await db_session.execute(_select(ModerationLogEntry.action).where(
        ModerationLogEntry.target_id == test_user_1.id, ModerationLogEntry.moderator_id.is_(None)))).scalars().all()
    assert logged == ["reset_guardian"]  # the owner's action is in the audit log (gate G-9)
    assert test_user_1.kid_mode
    assert _turn_off(client, token_user_1, OLD_CODE).json()["detail"]["code"] == "guardian_code_wrong"
    assert _turn_off(client, token_user_1, NEW_CODE).status_code == 200


async def test_an_expired_or_re_addressed_link_is_refused(client, db_session, letters, token_user_1, test_user_1,
                                                          monkeypatch):
    await _kid(db_session, test_user_1)
    client.post(FORGOT, json={}, headers=_auth(token_user_1))
    client.post(FORGOT, json={}, headers=_auth(token_user_1))
    late, fresh = _token(letters[0]), _token(letters[1])

    real_now = email_links._now
    monkeypatch.setattr(email_links, "_now", lambda: real_now() + timedelta(hours=2))  # past PASSWORD_RESET_TTL_S
    expired = client.post(CONFIRM, json={"token": late, "new_code": NEW_CODE})
    assert expired.status_code == 400 and expired.json()["detail"]["code"] == "email_link_invalid"
    monkeypatch.setattr(email_links, "_now", real_now)

    # The guardian moved the account to another address after the letter: the old letter no longer counts.
    test_user_1.email = "new-parent@example.org"
    await db_session.commit()
    moved = client.post(CONFIRM, json={"token": fresh, "new_code": NEW_CODE})
    assert moved.status_code == 400 and moved.json()["detail"]["code"] == "email_link_invalid"
    assert _turn_off(client, token_user_1, OLD_CODE).status_code == 200


def test_a_too_short_new_code_is_refused_by_the_schema(client):
    short = client.post(CONFIRM, json={"token": "x" * 20, "new_code": "12"})
    assert short.status_code == 422


async def test_wrong_guardian_codes_have_their_own_daily_limit(client, db_session, token_user_1, test_user_1, monkeypatch,
                                                              freeze_rate_limit_window):
    """
    Task 43.15 (P2-22): the code may be 4 characters, and the per-account login limit alone allowed ~960 guesses a day.
    Past RATE_LIMIT_GUARDIAN_FAILURES_PER_DAY wrong codes the right one is refused too, until the next day.
    """
    from src.core.config import settings

    await _kid(db_session, test_user_1)
    monkeypatch.setattr(settings, "RATE_LIMIT_GUARDIAN_FAILURES_PER_DAY", 2)
    for _ in range(2):
        assert _turn_off(client, token_user_1, "9999").json()["detail"]["code"] == "guardian_code_wrong"
    refused = _turn_off(client, token_user_1, OLD_CODE)
    assert (refused.status_code, refused.json()["detail"]["code"]) == (429, "too_many_guardian_attempts")


async def test_the_guardian_codes_daily_limit_holds_while_redis_is_down(client, db_session, token_user_1, test_user_1,
                                                                       monkeypatch, freeze_rate_limit_window):
    """
    Task 39.225: guardian_failures is an account guard - while Redis is down it counts in the process instead of letting
    every guess through (only the per-account login limit, ~960 a day per process, was left).
    """
    from src.api import rate_limit
    from src.core.config import settings

    async def redis_down(*args, **kwargs):
        raise ConnectionError("redis down")

    await _kid(db_session, test_user_1)
    monkeypatch.setattr(settings, "RATE_LIMIT_GUARDIAN_FAILURES_PER_DAY", 2)
    monkeypatch.setattr(rate_limit, "_count_in_window", redis_down)
    monkeypatch.setattr(rate_limit, "_step_in_window", redis_down)
    rate_limit._local.clear()
    try:
        for _ in range(2):
            wrong = _turn_off(client, token_user_1, "9999")
            assert (wrong.status_code, wrong.json()["detail"]["code"]) == (400, "guardian_code_wrong")
        refused = _turn_off(client, token_user_1, OLD_CODE)
        assert refused.status_code == 429, refused.text      # before 39.225: 200, the code turned kid mode off
        assert refused.json()["detail"]["code"] == "too_many_guardian_attempts"
    finally:
        rate_limit._local.clear()

