"""
A forgotten guardian code (task 41.11, owner decision P5): a letter with a one-time link goes to the account's confirmed
address (an address typed by the child is then ignored) or, when the account has none, to the address the guardian types
- bound once the link is used. The link sets a new code, kid mode stays on, the old code stops working; a used, expired
or re-addressed link is refused.
"""

import re
from datetime import timedelta

import pytest

from src.core.security import get_password_hash
from src.services import email_links, kid_mode, mailer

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


async def test_without_an_address_the_guardian_types_one_and_it_is_bound(client, db_session, letters, token_user_1,
                                                                         test_user_1):
    await _kid(db_session, test_user_1, email=None)
    missing = client.post(FORGOT, json={}, headers=_auth(token_user_1))
    assert missing.status_code == 409 and missing.json()["detail"]["code"] == "guardian_email_required"
    assert letters == []

    asked = client.post(FORGOT, json={"email": "Guardian@Example.org"}, headers=_auth(token_user_1))
    assert asked.status_code == 202 and letters[0][0] == "guardian@example.org"
    assert client.post(CONFIRM, json={"token": _token(letters[0]), "new_code": NEW_CODE}).status_code == 200
    await db_session.refresh(test_user_1)
    assert test_user_1.email == "guardian@example.org"


async def test_refusals_before_any_letter(client, db_session, letters, token_user_1, test_user_1, test_user_2):
    await _kid(db_session, test_user_1, email=None, code=None)
    no_code = client.post(FORGOT, json={"email": "parent@example.org"}, headers=_auth(token_user_1))
    assert no_code.status_code == 409 and no_code.json()["detail"]["code"] == "guardian_code_not_set"

    await _kid(db_session, test_user_1, email=None)
    test_user_2.email = "taken@example.org"
    await db_session.commit()
    taken = client.post(FORGOT, json={"email": "taken@example.org"}, headers=_auth(token_user_1))
    assert taken.status_code == 409 and taken.json()["detail"]["code"] == "email_taken"
    assert letters == []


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
