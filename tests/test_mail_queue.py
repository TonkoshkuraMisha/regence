"""
Task 41.1: letters go through the Celery queue with retries - a temporary SMTP failure is retried with a growing pause,
a permanent refusal (5xx) is dropped after one log line, and with the broker down the letter goes directly.
"""

import smtplib

import pytest

from src.core.config import settings
from src.services import mailer, task_dispatch
from src.worker import tasks


@pytest.mark.parametrize(("exc", "permanent"), [
    (smtplib.SMTPRecipientsRefused({"a@example.org": (550, b"no such mailbox")}), True),
    (smtplib.SMTPRecipientsRefused({"a@example.org": (450, b"mailbox busy")}), False),
    (smtplib.SMTPResponseException(554, b"rejected"), True),
    (smtplib.SMTPResponseException(421, b"try later"), False),
    (smtplib.SMTPServerDisconnected("dropped"), False),
    (OSError("network unreachable"), False),
])
def test_permanent_and_temporary_failures(exc, permanent):
    assert mailer.is_permanent(exc) is permanent


def test_the_pause_doubles_up_to_an_hour():
    assert [mailer.retry_delay_s(n) for n in range(8)] == [60, 120, 240, 480, 960, 1920, 3600, 3600]


async def test_a_letter_is_queued_and_goes_directly_only_without_the_broker(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.org")
    delivered: list[str] = []
    monkeypatch.setattr(mailer, "deliver", lambda to, subject, body: delivered.append(to))

    async def queued(to, subject, body):
        return True

    monkeypatch.setattr(task_dispatch, "schedule_mail", queued)
    await mailer.send("a@example.org", "s", "b")
    assert delivered == []

    async def broker_down(to, subject, body):
        return False

    monkeypatch.setattr(task_dispatch, "schedule_mail", broker_down)
    await mailer.send("a@example.org", "s", "b")
    assert delivered == ["a@example.org"]


def _run_task(monkeypatch, failure: BaseException | None):
    calls: list[str] = []

    def deliver(to, subject, body):
        calls.append(to)
        if failure is not None:
            raise failure

    monkeypatch.setattr(mailer, "deliver", deliver)
    return tasks.send_mail_task.apply(args=("a@example.org", "s", "b")), calls


def test_the_task_retries_a_temporary_failure_and_then_gives_up(monkeypatch):
    """Run eagerly, the retries happen at once: the first try and MAIL_MAX_RETRIES more, then it stops for good."""
    result, calls = _run_task(monkeypatch, smtplib.SMTPServerDisconnected("dropped"))
    assert len(calls) == mailer.MAIL_MAX_RETRIES + 1 and result.state == "SUCCESS"


def test_the_task_drops_a_permanent_refusal_without_retrying(monkeypatch):
    result, calls = _run_task(monkeypatch, smtplib.SMTPRecipientsRefused({"a@example.org": (550, b"no such mailbox")}))
    assert result.state == "SUCCESS" and calls == ["a@example.org"]


def test_the_task_delivers(monkeypatch):
    result, calls = _run_task(monkeypatch, None)
    assert result.state == "SUCCESS" and calls == ["a@example.org"]
