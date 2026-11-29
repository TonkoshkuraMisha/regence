"""
Patreon webhooks (task 25.4, src/services/patreon.py): off without the secret, a body not signed with it is refused, an
active patron of a granting event whose e-mail is a player's confirmed e-mail gets the sponsor badge once (the first
date stays), and nothing changes for a declined patron, an ending pledge, an unknown e-mail or a closed account.
"""

import hashlib
import hmac
import json
from datetime import UTC, datetime

import pytest

from src.core.config import settings

URL = "/api/v1/support/patreon"
SECRET = "webhook-secret"


def _member(status: str | None = "active_patron", email: str | None = "Ann@Example.org") -> dict:
    return {"data": {"id": "03ca69c3-ebea-4b9a-8fac-e4a837873254", "type": "member",
                     "attributes": {"email": email, "patron_status": status, "full_name": "Ann"},
                     "relationships": {"user": {"data": {"id": "123", "type": "user"}}}}}


def _post(client, payload, event: str = "members:pledge:create", secret: str = SECRET):
    body = json.dumps(payload).encode()
    signature = hmac.new(secret.encode(), body, hashlib.md5).hexdigest()
    return client.post(URL, content=body, headers={"X-Patreon-Event": event, "X-Patreon-Signature": signature,
                                                    "Content-Type": "application/json"})


@pytest.fixture
def webhook(monkeypatch):
    monkeypatch.setattr(settings, "PATREON_WEBHOOK_SECRET", SECRET)


def test_off_without_the_secret(client, monkeypatch):
    monkeypatch.setattr(settings, "PATREON_WEBHOOK_SECRET", "")
    assert _post(client, _member()).status_code == 404


def test_a_foreign_signature_is_refused(client, webhook):
    assert _post(client, _member(), secret="guess").status_code == 403
    bad = client.post(URL, content=b"not json", headers={
        "X-Patreon-Signature": hmac.new(SECRET.encode(), b"not json", hashlib.md5).hexdigest()})
    assert bad.status_code == 400


async def test_an_active_patron_gets_the_badge_once(client, webhook, db_session, test_user_1):
    test_user_1.email = "ann@example.org"
    await db_session.commit()
    assert _post(client, _member()).json() == {"result": "granted"}
    await db_session.refresh(test_user_1)
    first = test_user_1.sponsor_since
    assert first is not None
    assert _post(client, _member(), event="members:update").json() == {"result": "already"}
    await db_session.refresh(test_user_1)
    assert test_user_1.sponsor_since == first


@pytest.mark.parametrize(("payload", "event"), [
    (_member(status="declined_patron"), "members:update"),
    (_member(status=None), "members:create"),
    (_member(), "members:pledge:delete"),
    (_member(email=None), "members:pledge:create"),
    ({"data": "odd"}, "members:create"),
])
async def test_nothing_changes_for_others(client, webhook, db_session, test_user_1, payload, event):
    test_user_1.email = "ann@example.org"
    await db_session.commit()
    assert _post(client, payload, event=event).json() == {"result": "ignored"}
    await db_session.refresh(test_user_1)
    assert test_user_1.sponsor_since is None


async def test_no_matching_open_account(client, webhook, db_session, test_user_1):
    assert _post(client, _member()).json() == {"result": "no_player"}
    test_user_1.email = "ann@example.org"
    test_user_1.deletion_requested_at = datetime.now(UTC)
    await db_session.commit()
    assert _post(client, _member()).json() == {"result": "no_player"}
