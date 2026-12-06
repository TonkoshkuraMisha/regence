"""
Mail suppression (task 41.1, src/services/mail_suppression.py and src/api/mail.py): Brevo's delivery webhook is off
without its token and refuses a wrong one; a hard bounce, an invalid or blocked address or a spam complaint stops mail
to the address (stored only as a hash, idempotent per address), a soft bounce or any other event changes nothing;
mailer.send skips a suppressed address and still sends to others; deleting the account removes even the hash.
"""

import json

import pytest
from sqlalchemy import func, select

from src.core.config import settings
from src.models.mail_suppression import MailSuppression
from src.services import account, mail_suppression, mailer, task_dispatch

URL = "/api/v1/mail/brevo"
TOKEN = "brevo-webhook-token"


def _post(client, payload, token: str | None = TOKEN):
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return client.post(URL, content=body, headers=headers)


@pytest.fixture
def webhook(monkeypatch):
    monkeypatch.setattr(settings, "BREVO_WEBHOOK_TOKEN", TOKEN)


async def _rows(db_session) -> int:
    return int(await db_session.scalar(select(func.count()).select_from(MailSuppression)))


def test_off_without_the_token(client, monkeypatch):
    monkeypatch.setattr(settings, "BREVO_WEBHOOK_TOKEN", "")
    assert _post(client, {"event": "hard_bounce", "email": "a@example.org"}).status_code == 404


def test_a_missing_or_wrong_token_is_refused(client, webhook):
    assert _post(client, {"event": "hard_bounce", "email": "a@example.org"}, token=None).status_code == 403
    assert _post(client, {"event": "hard_bounce", "email": "a@example.org"}, token="guess").status_code == 403


def test_a_body_that_is_not_events_is_refused(client, webhook):
    assert _post(client, b"not json").status_code == 400
    assert _post(client, [1, 2]).status_code == 400
    assert _post(client, []).status_code == 400
    assert _post(client, b"[" * 100_000).status_code == 400  # nested past the parser's depth: 400, not 500


async def test_a_hard_bounce_suppresses_the_address_once(client, webhook, db_session):
    event = {"event": "hard_bounce", "email": "Ann@Example.org", "message-id": "<1@x>"}
    assert _post(client, event).json() == {"suppressed": 1}
    assert _post(client, event).json() == {"suppressed": 1}  # Brevo's retry changes nothing
    assert await _rows(db_session) == 1
    assert await mail_suppression.is_suppressed(db_session, "  ann@example.ORG ")
    stored = await db_session.scalar(select(MailSuppression.address_sha256))
    assert "ann" not in stored  # only the hash is kept


async def test_a_batch_suppresses_only_the_permanent_problems(client, webhook, db_session):
    events = [{"event": "spam", "email": "b@example.org"}, {"event": "soft_bounce", "email": "c@example.org"},
              {"event": "delivered", "email": "d@example.org"}, {"event": "blocked", "email": "e@example.org"},
              {"event": "hard_bounce"}]
    assert _post(client, events).json() == {"suppressed": 2}
    assert await mail_suppression.is_suppressed(db_session, "b@example.org")
    assert await mail_suppression.is_suppressed(db_session, "e@example.org")
    assert not await mail_suppression.is_suppressed(db_session, "c@example.org")
    assert not await mail_suppression.is_suppressed(db_session, "d@example.org")


async def test_send_skips_a_suppressed_address(monkeypatch, db_session):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.org")
    queued: list[str] = []

    async def queue(to, subject, body):
        queued.append(to)
        return True

    monkeypatch.setattr(task_dispatch, "schedule_mail", queue)
    await mail_suppression.record(db_session, [{"event": "hard_bounce", "email": "gone@example.org"}])
    await mailer.send("Gone@example.org", "s", "b")
    await mailer.send("here@example.org", "s", "b")
    assert queued == ["here@example.org"]


async def test_a_failed_check_still_sends(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.org")
    queued: list[str] = []

    async def queue(to, subject, body):
        queued.append(to)
        return True

    async def broken(db, email):
        raise RuntimeError("database down")

    monkeypatch.setattr(task_dispatch, "schedule_mail", queue)
    monkeypatch.setattr(mail_suppression, "is_suppressed", broken)
    await mailer.send("a@example.org", "s", "b")
    assert queued == ["a@example.org"]


async def test_deleting_the_account_forgets_its_address(db_session, test_user_1):
    test_user_1.email = "player@example.org"
    await db_session.commit()
    await mail_suppression.record(db_session, [{"event": "spam", "email": "player@example.org"},
                                               {"event": "spam", "email": "other@example.org"}])
    await account.anonymise(db_session, test_user_1)
    await db_session.commit()
    assert not await mail_suppression.is_suppressed(db_session, "player@example.org")
    assert await mail_suppression.is_suppressed(db_session, "other@example.org")
