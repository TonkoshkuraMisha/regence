"""
Lifetimes past their end (task 40.5, standard G-6: "what happens in minute 16, hour 25, day 15"), with an injected clock
instead of waiting: the access token works in minute 14 and is refused in minute 16 (ACCESS_TOKEN_EXPIRE_MINUTES = 15);
a password reset link works in minute 59 and is refused in minute 61 (PASSWORD_RESET_TTL_S); a guardian's consent link
is refused on day 8 (CLUB_CONSENT_TTL_S = 7 days). The refresh session's grace is in test_auth_sessions.py; the lifetimes
kept as Redis key expiries (the WebSocket ticket, refresh sessions) - tests/integration/test_lifetimes_real_redis.py.
"""

import re
from datetime import datetime, timedelta

import pytest

from src.core import security
from src.core.config import settings
from src.services import email_links, mailer


def _shifted_datetime(minutes_ago: float):
    """A datetime class whose now() is `minutes_ago` in the past: a token issued then."""

    class Then(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(minutes=minutes_ago)

    return Then


@pytest.mark.parametrize("minutes_ago, status", [(14, 200), (16, 401)])
def test_the_access_token_lives_fifteen_minutes(client, test_user_1, monkeypatch, minutes_ago, status):
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 15
    monkeypatch.setattr(security, "datetime", _shifted_datetime(minutes_ago))
    token = security.create_user_token(test_user_1)
    monkeypatch.undo()
    assert client.get("/api/v1/profile/me", headers={"Authorization": f"Bearer {token}"}).status_code == status


@pytest.fixture
def outbox(monkeypatch):
    sent: list[str] = []

    async def capture(to: str, subject: str, body: str) -> None:
        sent.append(body)

    monkeypatch.setattr(mailer, "send", capture)
    return sent


@pytest.mark.parametrize("minutes_later, status", [(59, 204), (61, 400)])
async def test_a_reset_link_lives_one_hour(client, db_session, test_user_1, outbox, monkeypatch, minutes_later, status):
    test_user_1.email = "player1@example.org"
    await db_session.commit()
    assert client.post("/api/v1/account/password-reset", json={"email": "player1@example.org"}).status_code == 202
    token = re.search(r"token=([\w-]+)", outbox[0]).group(1)
    real_now = email_links._now
    monkeypatch.setattr(email_links, "_now", lambda: real_now() + timedelta(minutes=minutes_later))
    answer = client.post("/api/v1/account/password-reset/confirm", json={"token": token, "new_password": "brand-new-pass"})
    assert answer.status_code == status


async def test_a_guardian_consent_link_is_refused_on_day_eight(db_session, test_user_2, outbox, monkeypatch):
    from src.core.errors import ApiError

    test_user_2.kid_mode, test_user_2.email = True, "parent@example.org"
    await db_session.commit()
    await email_links.request_club_consent(db_session, test_user_2, 1, "Club", "coach")
    token = re.search(r"token=([\w-]+)", outbox[0]).group(1)
    real_now = email_links._now
    monkeypatch.setattr(email_links, "_now", lambda: real_now() + timedelta(seconds=settings.CLUB_CONSENT_TTL_S, days=1))
    with pytest.raises(ApiError) as refused:
        await email_links.consume_club_consent(db_session, token)
    assert refused.value.code == "email_link_invalid"
