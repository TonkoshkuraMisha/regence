"""Consent to the terms at registration (task 23.1): the client path (POST /auth/register) and the pure rules in legal.py."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.core.errors import ApiError
from src.models.user import User
from src.services import legal

REGISTER = "/api/v1/auth/register"


@pytest.fixture
def consent_required(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_TERMS_CONSENT", True)


def test_registration_without_consent_is_refused(client, consent_required):
    res = client.post(REGISTER, json={"username": "NoConsent", "password": "secret-test-123"})
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "terms_not_accepted"


@pytest.mark.asyncio
async def test_registration_with_consent_records_version_and_time(client, db_session, consent_required):
    res = client.post(REGISTER, json={"username": "Agreed", "password": "secret-test-123", "accept_terms": True})
    assert res.status_code == 201
    user = (await db_session.execute(select(User).where(User.username == "Agreed"))).scalar_one()
    assert user.terms_version == legal.TERMS_VERSION
    assert user.terms_accepted_at is not None


def test_consent_check_can_be_switched_off(client):
    """Test environment (REQUIRE_TERMS_CONSENT=false): registration without the consent box succeeds."""
    assert client.post(REGISTER, json={"username": "Relaxed", "password": "secret-test-123"}).status_code == 201


def test_require_consent_rules():
    legal.require_consent(True, True)
    legal.require_consent(False, False)
    with pytest.raises(ApiError) as err:
        legal.require_consent(False, True)
    assert err.value.detail["code"] == "terms_not_accepted"


def test_record_consent_is_empty_without_acceptance():
    user = User(username="x", hashed_password="h")
    legal.record_consent(user, False)
    assert user.terms_version is None and user.terms_accepted_at is None
    stamp = datetime(2026, 11, 21, tzinfo=UTC)
    legal.record_consent(user, True, now=stamp)
    assert (user.terms_version, user.terms_accepted_at) == (legal.TERMS_VERSION, stamp)


# Re-acceptance of a new edition (task 36.4): the pure rule and the client path (GET /profile/me, POST /account/accept-terms).

def test_consent_outdated_rule():
    player = User(username="p", is_bot=False, is_archive=False, terms_version="2026-11-24")
    assert legal.consent_outdated(player, required=True)
    assert not legal.consent_outdated(player, required=False)
    player.terms_version = None  # registered before consent was recorded
    assert legal.consent_outdated(player, required=True)
    player.terms_version = legal.TERMS_VERSION
    assert not legal.consent_outdated(player, required=True)
    bot = User(username="b", is_bot=True, is_archive=False, terms_version=None)
    assert not legal.consent_outdated(bot, required=True)


@pytest.mark.asyncio
async def test_player_with_an_old_edition_is_asked_and_accepts(client, db_session, test_user_1, token_user_1,
                                                               consent_required):
    test_user_1.terms_version = "2026-11-24"
    await db_session.commit()
    headers = {"Authorization": f"Bearer {token_user_1}"}
    me = client.get("/api/v1/profile/me", headers=headers).json()
    assert me["consent_outdated"] is True and me["terms_version"] == legal.TERMS_VERSION
    res = client.post("/api/v1/account/accept-terms", headers=headers)
    assert res.status_code == 200 and res.json()["terms_version"] == legal.TERMS_VERSION
    assert client.get("/api/v1/profile/me", headers=headers).json()["consent_outdated"] is False


def test_accept_terms_requires_login(client):
    assert client.post("/api/v1/account/accept-terms").status_code == 401
