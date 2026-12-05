"""
Lifetimes past their end (task 40.5, standard G-6: "what happens in minute 16, hour 25, day 15"), with an injected clock
instead of waiting: the access token works in minute 14 and is refused in minute 16 (ACCESS_TOKEN_EXPIRE_MINUTES = 15);
a password reset link works in minute 59 and is refused in minute 61 (PASSWORD_RESET_TTL_S); a guardian's consent link
is refused on day 8 (CLUB_CONSENT_TTL_S = 7 days); an address confirmation link confirms in hour 23 and is refused in
hour 25 (EMAIL_VERIFY_TTL_S); a beta invitation code deducts a use a second before expires_at and
not a second after; a chat ban holds in hour 23 and lifts by itself in hour 25 (CHAT_BAN_HOURS = 24). The refresh
session's grace is in test_auth_sessions.py; the lifetimes kept as Redis key expiries (the WebSocket ticket, refresh
sessions, the invitation by link) - tests/integration/test_lifetimes_real_redis.py.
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


async def test_a_beta_invitation_works_until_its_end_and_not_a_second_after(db_session, monkeypatch):
    """Standard G-6 for invitation codes (task 40.5): the registration deducts a use until expires_at, not after it."""
    from datetime import UTC

    from sqlalchemy import select

    from src.models.beta import Invite
    from src.services import beta

    start = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    db_session.add(Invite(code="WEEK1", expires_at=start + timedelta(days=7)))
    await db_session.commit()
    monkeypatch.setattr(beta, "_now", lambda: start + timedelta(days=7) - timedelta(seconds=1))
    assert await beta.consume_invite(db_session, "week1") is not None
    monkeypatch.setattr(beta, "_now", lambda: start + timedelta(days=7, seconds=1))
    assert await beta.consume_invite(db_session, "week1") is None
    assert beta.invite_state((await db_session.execute(select(Invite))).scalar_one(), beta._now()) == "expired"


@pytest.mark.parametrize("hours_later, banned", [(23, True), (25, False)])
def test_a_chat_ban_holds_for_its_hours_and_lifts_by_itself(test_user_1, hours_later, banned):
    """Standard G-6 for the moderator's chat ban (CHAT_BAN_HOURS = 24): hour 23 - still banned, hour 25 - free again."""
    from datetime import UTC

    from src.services import moderation

    decided = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    assert moderation.CHAT_BAN_HOURS == 24
    test_user_1.chat_banned_until = decided + timedelta(hours=moderation.CHAT_BAN_HOURS)
    assert moderation.chat_banned(test_user_1, now=decided + timedelta(hours=hours_later)) is banned


@pytest.mark.parametrize("hours_later, confirmed", [(23, True), (25, False)])
async def test_an_address_confirmation_link_lives_one_day(db_session, test_user_1, outbox, monkeypatch, hours_later,
                                                            confirmed):
    """Standard G-6 for the confirmation link (EMAIL_VERIFY_TTL_S, a day): hour 23 confirms, hour 25 is refused."""
    from src.core.errors import ApiError

    assert settings.EMAIL_VERIFY_TTL_S == 24 * 3600
    await email_links.request_verification(db_session, test_user_1, "player1@example.org", "en")
    token = re.search(r"token=([\w-]+)", outbox[0]).group(1)
    real_now = email_links._now
    monkeypatch.setattr(email_links, "_now", lambda: real_now() + timedelta(hours=hours_later))
    if confirmed:
        assert (await email_links.confirm_verification(db_session, token)).email == "player1@example.org"
    else:
        with pytest.raises(ApiError) as refused:
            await email_links.confirm_verification(db_session, token)
        assert refused.value.code == "email_link_invalid"
