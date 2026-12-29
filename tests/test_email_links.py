# --- FILE: tests/test_email_links.py ---
"""E-mail and password reset by link (task 17.5): emails are intercepted, links are single-use and expire."""

import importlib.util
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text, update

from src.core.security import get_password_hash
from src.models.email_token import EmailToken
from src.models.user import User
from src.services import mail_suppression, mailer

API = "/api/v1/account"
PASSWORD = "secret-pass-1"


@pytest.fixture
def outbox(monkeypatch):
    """Emails instead of SMTP: (to, subject, body)."""
    sent: list[tuple[str, str, str]] = []

    async def capture(to, subject, body):
        sent.append((to, subject, body))

    monkeypatch.setattr(mailer, "send", capture)
    return sent


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def link_token(body: str) -> str:
    return re.search(r"token=([\w-]+)", body).group(1)


async def with_password(db_session, user: User) -> None:
    user.hashed_password = get_password_hash(PASSWORD)
    await db_session.commit()


async def verified(client, db_session, user, token, outbox, email="alice@example.com") -> None:
    await with_password(db_session, user)
    assert client.post(f"{API}/email", headers=auth(token),
                       json={"email": email, "password": PASSWORD, "language": "uk"}).status_code == 202
    assert client.post(f"{API}/email/verify", json={"token": link_token(outbox[-1][2])}).status_code == 200


async def test_email_is_linked_only_after_the_link(client, db_session, test_user_1, token_user_1, outbox):
    await with_password(db_session, test_user_1)
    response = client.post(f"{API}/email", headers=auth(token_user_1),
                           json={"email": "Alice@Example.com", "password": PASSWORD, "language": "uk"})
    assert response.status_code == 202
    to, subject, body = outbox[-1]
    assert to == "alice@example.com" and subject == "Підтвердіть e-mail для regence" and "/verify-email?token=" in body
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()["email"] is None

    token = link_token(body)
    assert client.post(f"{API}/email/verify", json={"token": token}).json() == {"email": "alice@example.com"}
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()["email"] == "alice@example.com"
    # The link is single-use.
    again = client.post(f"{API}/email/verify", json={"token": token})
    assert again.status_code == 400 and again.json()["detail"]["code"] == "email_link_invalid"


async def test_email_needs_password_and_cannot_be_taken_twice(
        client, db_session, test_user_1, token_user_1, test_user_2, token_user_2, outbox):
    await verified(client, db_session, test_user_1, token_user_1, outbox)
    await with_password(db_session, test_user_2)
    wrong = client.post(f"{API}/email", headers=auth(token_user_2),
                        json={"email": "bob@example.com", "password": "nope-nope"})
    assert wrong.status_code == 400
    # Task 45.16 (C-8): a taken address answers as a free one would (no "already registered" oracle); its owner gets a
    # notice instead of a link, and nothing is linked.
    before = len(outbox)
    taken = client.post(f"{API}/email", headers=auth(token_user_2),
                        json={"email": "ALICE@example.com", "password": PASSWORD})
    free = client.post(f"{API}/email", headers=auth(token_user_2), json={"email": "carol@example.com", "password": PASSWORD})
    assert taken.status_code == free.status_code < 300 and taken.json() == free.json()
    to, subject, body = outbox[before]
    assert to == "alice@example.com" and "already linked" in subject and "token=" not in body



async def test_no_letter_is_sent_while_the_session_holds_a_transaction(db_session, test_user_1, test_user_2, monkeypatch):
    """Task 39.228: the notice to a taken address and the link to a free one both go out with the session's transaction
    ended - with the broker down mailer.send talks SMTP directly, and a pool connection must not wait for it."""
    from src.services import email_links

    test_user_1.email = "alice@example.com"
    await db_session.commit()
    held: list[tuple[str, bool]] = []

    async def watching(to, subject, body):
        held.append((to, "token=" in body, db_session.in_transaction()))

    monkeypatch.setattr(mailer, "send", watching)
    await email_links.request_verification(db_session, test_user_2, "Alice@Example.com", "en")   # taken: the notice
    await email_links.request_verification(db_session, test_user_2, "carol@example.com", "en")   # free: the link
    # (address, a link in the letter, a transaction open): the notice carries no link, the free address gets one
    assert held == [("alice@example.com", False, False), ("carol@example.com", True, False)]


async def test_an_address_that_bounced_for_good_is_refused(client, db_session, test_user_1, token_user_1, outbox):
    """Task 41.1: the provider reported the address as undeliverable - the player is told instead of waiting."""
    await with_password(db_session, test_user_1)
    await mail_suppression.record(db_session, [{"event": "hard_bounce", "email": "gone@example.com"}])
    refused = client.post(f"{API}/email", headers=auth(token_user_1),
                          json={"email": "Gone@Example.com", "password": PASSWORD})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "email_undeliverable"
    assert outbox == []
    ok = client.post(f"{API}/email", headers=auth(token_user_1), json={"email": "fine@example.com", "password": PASSWORD})
    assert ok.status_code < 300 and len(outbox) == 1

async def test_password_reset_by_link(client, db_session, test_user_1, token_user_1, outbox):
    await verified(client, db_session, test_user_1, token_user_1, outbox)
    assert client.post(f"{API}/password-reset", json={"email": "alice@example.com", "language": "uk"}).status_code == 202
    to, subject, body = outbox[-1]
    assert subject == "Скидання пароля regence" and "/reset-password?token=" in body
    token = link_token(body)
    from src.db import redis as redis_module
    from src.services import auth_sessions
    signed_in = await auth_sessions.issue(test_user_1.id, test_user_1.token_version or 0)

    assert client.post(f"{API}/password-reset/confirm",
                       json={"token": token, "new_password": "brand-new-pass"}).status_code == 204
    # Old sessions are revoked, the new password works, the link does not work a second time.
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).status_code == 401
    # The signed-in devices and their refresh keys are erased too, like "log out everywhere" (task 51.8).
    assert await redis_module.redis_client.get(auth_sessions._key(signed_in)) is None
    assert await redis_module.redis_client.hgetall(auth_sessions._sessions_key(test_user_1.id)) == {}
    login = client.post("/api/v1/auth/login", data={"username": test_user_1.username, "password": "brand-new-pass"})
    assert login.status_code == 200
    reused = client.post(f"{API}/password-reset/confirm", json={"token": token, "new_password": "another-pass-1"})
    assert reused.status_code == 400


async def test_a_redis_failure_erasing_devices_after_a_reset_still_answers_success(
        client, db_session, test_user_1, token_user_1, outbox, monkeypatch,
):
    # Review of #860: the reset is committed (the password changed, the link consumed) before the devices are erased; a
    # failure there used to answer 500. The version bump already refuses the old cookie.
    from src.services import auth_sessions

    await verified(client, db_session, test_user_1, token_user_1, outbox)
    assert client.post(f"{API}/password-reset", json={"email": "alice@example.com", "language": "en"}).status_code == 202
    token = link_token(outbox[-1][2])
    old_cookie = await auth_sessions.issue(test_user_1.id, test_user_1.token_version or 0)

    async def unreachable(user_id):
        raise auth_sessions.SessionStoreUnavailable("Redis is restarting")

    monkeypatch.setattr(auth_sessions, "forget_all", unreachable)
    assert client.post(f"{API}/password-reset/confirm",
                       json={"token": token, "new_password": "brand-new-pass"}).status_code == 204
    client.cookies.set(auth_sessions.REFRESH_COOKIE, old_cookie, path="/api/v1/auth")
    assert client.post("/api/v1/auth/refresh").status_code == 401
    login = client.post("/api/v1/auth/login", data={"username": test_user_1.username, "password": "brand-new-pass"})
    assert login.status_code == 200


async def test_reset_answer_does_not_reveal_unknown_addresses(client, outbox):
    response = client.post(f"{API}/password-reset", json={"email": "nobody@example.com"})
    assert response.status_code == 202 and outbox == []


async def test_expired_reset_link_is_rejected(client, db_session, test_user_1, token_user_1, outbox):
    await verified(client, db_session, test_user_1, token_user_1, outbox)
    client.post(f"{API}/password-reset", json={"email": "alice@example.com"})
    token = link_token(outbox[-1][2])
    await db_session.execute(update(EmailToken).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
    await db_session.commit()
    expired = client.post(f"{API}/password-reset/confirm", json={"token": token, "new_password": "brand-new-pass"})
    assert expired.status_code == 400 and expired.json()["detail"]["code"] == "email_link_invalid"


async def test_letters_per_address_are_limited(client, monkeypatch, outbox, freeze_rate_limit_window):
    from src.core.config import settings

    monkeypatch.setattr(settings, "RATE_LIMIT_EMAIL_PER_ADDRESS", 2)
    for _ in range(2):
        assert client.post(f"{API}/password-reset", json={"email": "victim@example.com"}).status_code == 202
    blocked = client.post(f"{API}/password-reset", json={"email": "victim@example.com"})
    assert blocked.status_code == 429 and blocked.json()["detail"]["code"] == "too_many_emails"


def test_bad_address_is_rejected(client):
    assert client.post(f"{API}/password-reset", json={"email": "not-an-address"}).status_code == 422


async def test_mail_goes_to_the_log_without_smtp(caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="src.services.mailer"):
        await mailer.send("a@example.com", "Subject", "Body with link")
    assert "Body with link" in caplog.text


def test_a_junk_reset_token_takes_no_hashing_slot(client, monkeypatch):
    """Independent review of #494: the link is checked before the slow hash, so junk tokens cannot starve logins."""
    from src.services import email_links

    async def no_hash(*args, **kwargs):
        raise AssertionError("a password must not be hashed for an invalid link")

    monkeypatch.setattr(email_links, "hash_password", no_hash)
    refused = client.post(f"{API}/password-reset/confirm", json={"token": "j" * 43, "new_password": "a-new-password-1"})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "email_link_invalid"


# --- A child's address is the guardian's (cold audit 03.12.2026, task 39.2) -----------------------------------------

GUARDIAN_CODE = "guardian-code-42"


async def _child(db_session, user) -> None:
    """A child's account: kid mode with a guardian code, the child knows the account password."""
    await with_password(db_session, user)
    user.kid_mode = True
    user.kid_guardian_hash = get_password_hash(GUARDIAN_CODE)
    await db_session.commit()


async def test_a_child_cannot_rebind_the_address_with_the_password(
        client, db_session, test_user_1, token_user_1, outbox):
    await _child(db_session, test_user_1)
    by_password = client.post(f"{API}/email", headers=auth(token_user_1),
                              json={"email": "kid@example.com", "password": PASSWORD})
    assert by_password.status_code == 400 and by_password.json()["detail"]["code"] == "guardian_code_wrong"
    assert outbox == []

    by_guardian = client.post(f"{API}/email", headers=auth(token_user_1),
                              json={"email": "parent@example.com", "guardian_code": GUARDIAN_CODE})
    assert by_guardian.status_code == 202 and outbox[-1][0] == "parent@example.com"
    assert client.post(f"{API}/email/verify", json={"token": link_token(outbox[-1][2])}).status_code == 200

    remove = client.post(f"{API}/email/remove", headers=auth(token_user_1), json={"password": PASSWORD})
    assert remove.status_code == 400 and remove.json()["detail"]["code"] == "guardian_code_wrong"
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()["email"] == "parent@example.com"
    removed = client.post(f"{API}/email/remove", headers=auth(token_user_1), json={"guardian_code": GUARDIAN_CODE})
    assert removed.status_code == 204


async def test_setting_a_guardian_code_forgets_the_address_the_child_bound(
        client, db_session, test_user_1, token_user_1, outbox):
    """
    Task 39.21 (P0): the child bound their own address with the password, then a guardian code was set on the account.
    The address is forgotten and the pending links spent, so "forgot the guardian code" and the club consent cannot
    reach the child's own mailbox - the child could otherwise set a new code and turn kid mode off.
    """
    await verified(client, db_session, test_user_1, token_user_1, outbox, email="kid@example.com")
    assert client.post(f"{API}/email", headers=auth(token_user_1),
                       json={"email": "kid2@example.com", "password": PASSWORD}).status_code == 202  # still pending
    pending = link_token(outbox[-1][2])

    on = client.post(f"{API}/kid-mode", headers=auth(token_user_1),
                     json={"enabled": True, "password": PASSWORD, "guardian_code": GUARDIAN_CODE})
    assert on.status_code == 200 and on.json() == {"kid_mode": True, "kid_guardian_code": True, "email": None}
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()["email"] is None
    late = client.post(f"{API}/email/verify", json={"token": pending})
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"
    letters = len(outbox)
    forgot = client.post(f"{API}/guardian-code/forgot", headers=auth(token_user_1), json={})
    assert forgot.status_code == 409 and forgot.json()["detail"]["code"] == "guardian_email_required"
    assert len(outbox) == letters
    # The guardian binds their own address with the code; the letters go there from now on.
    bound = client.post(f"{API}/email", headers=auth(token_user_1),
                        json={"email": "parent@example.com", "guardian_code": GUARDIAN_CODE})
    assert bound.status_code == 202 and outbox[-1][0] == "parent@example.com"


async def test_kid_mode_without_a_guardian_code_keeps_the_address(
        client, db_session, test_user_1, token_user_1, outbox):
    """Kid mode a player turns on for themselves, with no guardian code, sends no guardian letters: the address stays."""
    await verified(client, db_session, test_user_1, token_user_1, outbox, email="self@example.com")
    on = client.post(f"{API}/kid-mode", headers=auth(token_user_1), json={"enabled": True, "password": PASSWORD})
    assert on.status_code == 200 and on.json()["kid_guardian_code"] is False
    assert client.get("/api/v1/profile/me", headers=auth(token_user_1)).json()["email"] == "self@example.com"


def _migration_statements(revision: str) -> tuple[str, ...]:
    """The data statements of a migration module (its STATEMENTS), loaded from migrations/versions."""
    path = next(Path("migrations/versions").glob(f"{revision}_*.py"))
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.STATEMENTS


async def test_the_migration_forgets_child_addresses_bound_before_the_fix(
        client, db_session, test_user_1, token_user_1, test_user_2, token_user_2, outbox):
    """Migration d8a4c2e6f9b3 (task 39.2): a child's address bound by the password, and the child's pending link, are
    forgotten; an adult's address stays."""
    await verified(client, db_session, test_user_2, token_user_2, outbox, email="adult@example.com")
    await verified(client, db_session, test_user_1, token_user_1, outbox, email="kid@example.com")
    assert client.post(f"{API}/email", headers=auth(token_user_1),
                       json={"email": "kid2@example.com", "password": PASSWORD}).status_code == 202  # still pending
    await _child(db_session, test_user_1)  # the account is a child's (the state the old code allowed)

    for statement in _migration_statements("d8a4c2e6f9b3"):
        await db_session.execute(text(statement))
    await db_session.commit()

    emails = dict((await db_session.execute(select(User.id, User.email))).all())
    assert emails[test_user_1.id] is None and emails[test_user_2.id] == "adult@example.com"
    pending = client.post(f"{API}/email/verify", json={"token": link_token(outbox[-1][2])})
    assert pending.status_code == 400 and pending.json()["detail"]["code"] == "email_link_invalid"


def test_the_suite_never_takes_smtp_from_the_developers_env():
    """
    Task 45.15: tests/conftest.py empties SMTP_HOST before the settings load, so no test sends a real letter through
    the SMTP account of a developer's .env (the variable beats the .env file). Without that line this test fails on any
    host whose .env or environment sets SMTP_HOST.
    """
    from src.core.config import settings

    assert settings.SMTP_HOST == ""


def test_the_reset_answer_does_not_wait_for_the_letter(client, monkeypatch):
    """Task 43.15 (P2-23): the letter is prepared after the answer, so the answer's time tells nothing about the address."""
    from src.services import email_links

    order = []

    async def slow_reset(db, email, language):
        order.append("letter")
        raise RuntimeError("mail provider down")              # a failure is logged, never shown

    monkeypatch.setattr(email_links, "request_reset", slow_reset)
    response = client.post(f"{API}/password-reset", json={"email": "alice@example.com"})
    order.append("answer")
    assert response.status_code == 202
    assert order == ["letter", "answer"]                      # the test client runs background work before returning


async def _reset_letter(client, db_session, user, token, outbox) -> str:
    await verified(client, db_session, user, token, outbox)
    assert client.post(f"{API}/password-reset", json={"email": "alice@example.com", "language": "en"}).status_code == 202
    return link_token(outbox[-1][2])


def _reset_with(client, link: str):
    return client.post(f"{API}/password-reset/confirm", json={"token": link, "new_password": "late-letter-pass"})


async def test_a_reset_letter_sent_before_a_password_change_is_spent(client, db_session, test_user_1, token_user_1,
                                                                      outbox):
    """Task 39.88: the owner changed the password after a reset was asked (maybe by someone else): the letter is void."""
    link = await _reset_letter(client, db_session, test_user_1, token_user_1, outbox)
    changed = client.post("/api/v1/auth/change-password", headers=auth(token_user_1),
                          json={"current_password": PASSWORD, "new_password": "owner-new-pass-1"})
    assert changed.status_code == 200
    late = _reset_with(client, link)
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"


async def test_a_reset_letter_is_spent_when_the_address_is_unbound(client, db_session, test_user_1, token_user_1,
                                                                    outbox):
    """Task 39.88: "afterwards the password cannot be reset by e-mail" holds for the letters already sent too."""
    link = await _reset_letter(client, db_session, test_user_1, token_user_1, outbox)
    removed = client.post(f"{API}/email/remove", headers=auth(token_user_1), json={"password": PASSWORD})
    assert removed.status_code == 204
    late = _reset_with(client, link)
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"


async def test_a_reset_letter_works_only_for_the_address_still_bound(client, db_session, test_user_1, token_user_1,
                                                                      outbox):
    """Task 39.88: the address was replaced since the letter (by any path): the old address's letter is void."""
    link = await _reset_letter(client, db_session, test_user_1, token_user_1, outbox)
    await db_session.execute(update(User).where(User.id == test_user_1.id).values(email="bob@example.com"))
    await db_session.commit()
    late = _reset_with(client, link)
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"


async def test_the_browser_that_resets_the_password_stays_a_known_device(client, db_session, test_user_1,
                                                                          token_user_1, outbox):
    """
    Task 39.88: the reset ends every known device with the token version (TD-32), like change_password; unlike it, the
    reset gave the browser no new mark, so an owner resetting during a guessing attack shared the locked counter.
    """
    from src.services import known_device

    await verified(client, db_session, test_user_1, token_user_1, outbox)
    assert client.post(f"{API}/password-reset", json={"email": "alice@example.com", "language": "en"}).status_code == 202
    done = client.post(f"{API}/password-reset/confirm",
                       json={"token": link_token(outbox[-1][2]), "new_password": "brand-new-pass"})
    assert done.status_code == 204
    mark = done.cookies.get(known_device.KNOWN_DEVICE_COOKIE)
    await db_session.refresh(test_user_1)
    key = test_user_1.username_key or test_user_1.username.casefold()
    assert mark and known_device.device_of(mark, key, token_version=test_user_1.token_version) is not None


async def _intruder_letter(client, db_session, user, token, outbox) -> str:
    """
    Task 39.116 (cold audit 22.12): the owner's address is confirmed; someone who knows the leaked password asks to bind
    their own mailbox and keeps the letter. Returns the letter's link.
    """
    await verified(client, db_session, user, token, outbox)
    assert client.post(f"{API}/email", headers=auth(token),
                       json={"email": "intruder@example.com", "password": PASSWORD, "language": "en"}).status_code == 202
    assert outbox[-1][0] == "intruder@example.com"
    return link_token(outbox[-1][2])


def _address_unchanged_after(client, link: str, token: str) -> None:
    late = client.post(f"{API}/email/verify", json={"token": link})
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"
    assert client.get("/api/v1/profile/me", headers=auth(token)).json()["email"] == "alice@example.com"


async def test_an_address_letter_sent_before_a_password_change_is_spent(client, db_session, test_user_1, token_user_1,
                                                                         outbox):
    """Task 39.116: the change answers a leak, so the intruder's pending address no longer binds (then a reset took all)."""
    link = await _intruder_letter(client, db_session, test_user_1, token_user_1, outbox)
    changed = client.post("/api/v1/auth/change-password", headers=auth(token_user_1),
                          json={"current_password": PASSWORD, "new_password": "owner-new-pass-1"})
    assert changed.status_code == 200
    _address_unchanged_after(client, link, changed.json()["access_token"])


async def test_an_address_letter_sent_before_a_password_reset_is_spent(client, db_session, test_user_1, token_user_1,
                                                                        outbox):
    """Task 39.116: a reset by e-mail spends the pending address letters as well as the other reset letters."""
    link = await _intruder_letter(client, db_session, test_user_1, token_user_1, outbox)
    assert client.post(f"{API}/password-reset", json={"email": "alice@example.com", "language": "en"}).status_code == 202
    assert _reset_with(client, link_token(outbox[-1][2])).status_code == 204
    late = client.post(f"{API}/email/verify", json={"token": link})
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"
    await db_session.refresh(test_user_1)
    assert test_user_1.email == "alice@example.com"


async def test_an_address_letter_sent_before_log_out_everywhere_is_spent(client, db_session, test_user_1,
                                                                          token_user_1, outbox):
    """Task 39.116: "log out everywhere" is how the owner shuts an intruder out; their pending address goes with them."""
    link = await _intruder_letter(client, db_session, test_user_1, token_user_1, outbox)
    assert client.post("/api/v1/auth/logout-all", headers=auth(token_user_1)).status_code == 204
    late = client.post(f"{API}/email/verify", json={"token": link})
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"
    await db_session.refresh(test_user_1)
    assert test_user_1.email == "alice@example.com"


async def test_an_address_letter_sent_before_closing_the_account_is_spent(client, db_session, test_user_1,
                                                                           token_user_1, outbox):
    """Review of 39.116: closing the account after a leak ends the intruder's pending address as well."""
    link = await _intruder_letter(client, db_session, test_user_1, token_user_1, outbox)
    assert client.post(f"{API}/delete", headers=auth(token_user_1), json={"password": PASSWORD}).status_code == 200
    late = client.post(f"{API}/email/verify", json={"token": link})
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"
    await db_session.refresh(test_user_1)
    assert test_user_1.email == "alice@example.com"


async def test_a_password_change_racing_a_reset_is_refused(client, db_session, test_user_1, token_user_1, monkeypatch):
    """
    Task 39.122: the owner's reset by e-mail commits while the change (which proved the old, leaked password) hashes its
    new one - the change is refused and the reset's password stands.
    """
    from src.api import auth as auth_routes

    await with_password(db_session, test_user_1)
    real = auth_routes.hash_password
    owner_hash = get_password_hash("the-owners-reset-pass")

    async def reset_meanwhile(password: str) -> str:
        await db_session.execute(update(User).where(User.id == test_user_1.id).values(hashed_password=owner_hash))
        await db_session.commit()
        return await real(password)

    monkeypatch.setattr(auth_routes, "hash_password", reset_meanwhile)
    refused = client.post("/api/v1/auth/change-password", headers=auth(token_user_1),
                          json={"current_password": PASSWORD, "new_password": "the-intruders-new-pass"})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "wrong_current_password"
    await db_session.refresh(test_user_1)
    assert test_user_1.hashed_password == owner_hash


async def test_a_password_change_after_log_out_everywhere_is_refused(client, db_session, test_user_1, token_user_1,
                                                                     monkeypatch):
    """
    Review of 39.122: "log out everywhere" lands while the change hashes its new password - the session asking for the
    change is revoked, so it gets no new password and no fresh session (401, as get_current_user answers next).
    """
    from src.api import auth as auth_routes

    await with_password(db_session, test_user_1)
    real = auth_routes.hash_password

    async def revoked_meanwhile(password: str) -> str:
        await db_session.execute(update(User).where(User.id == test_user_1.id)
                                 .values(token_version=User.token_version + 1))
        await db_session.commit()
        return await real(password)

    monkeypatch.setattr(auth_routes, "hash_password", revoked_meanwhile)
    refused = client.post("/api/v1/auth/change-password", headers=auth(token_user_1),
                          json={"current_password": PASSWORD, "new_password": "a-late-new-pass-1"})
    assert refused.status_code == 401 and refused.json()["detail"]["code"] == "not_authenticated"


async def test_a_new_address_is_told_to_the_old_one(client, db_session, test_user_1, token_user_1, outbox):
    """
    Task 39.126 (review of 39.116): an intruder who followed a confirmation link before the owner shut them out has
    already moved the account to their address - the owner learns it at the old one: a notice with the new address
    masked and no link (nothing in it can be used to act on the account).
    """
    await verified(client, db_session, test_user_1, token_user_1, outbox)
    assert len(outbox) == 1                                       # the first address: nobody else to tell
    assert client.post(f"{API}/email", headers=auth(token_user_1),
                       json={"email": "new@example.com", "password": PASSWORD, "language": "en"}).status_code == 202
    assert client.post(f"{API}/email/verify", json={"token": link_token(outbox[-1][2])}).status_code == 200
    to, subject, body = outbox[-1]
    assert to == "alice@example.com"
    assert "ne***@example.com" in body and "new@example.com" not in body
    assert "http" not in body and "token=" not in body


async def test_an_unlinked_address_is_told(client, db_session, test_user_1, token_user_1, outbox):
    """Review of 39.126: unlinking the owner's address first and binding one's own after it is told too."""
    await verified(client, db_session, test_user_1, token_user_1, outbox)
    assert client.post(f"{API}/email/remove", headers=auth(token_user_1),
                       json={"password": PASSWORD}).status_code == 204
    to, subject, body = outbox[-1]
    assert to == "alice@example.com" and subject == mailer.TEMPLATES["address_removed"]["en"][0]
    assert "http" not in body and "token=" not in body


async def test_the_notice_is_in_the_players_language(client, db_session, test_user_1, token_user_1, outbox):
    await verified(client, db_session, test_user_1, token_user_1, outbox)
    test_user_1.language = "uk"
    await db_session.commit()
    assert client.post(f"{API}/email", headers=auth(token_user_1),
                       json={"email": "new@example.com", "password": PASSWORD, "language": "uk"}).status_code == 202
    assert client.post(f"{API}/email/verify", json={"token": link_token(outbox[-1][2])}).status_code == 200
    assert outbox[-1][1] == mailer.TEMPLATES["address_changed"]["uk"][0]
