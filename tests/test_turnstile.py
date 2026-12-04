"""
Task 41.2: the sign-up's bot check (Cloudflare Turnstile). Off without keys; on, POST /auth/register passes only with
a token Cloudflare confirms, a failure towards Cloudflare refuses, and the site key reaches the page by /beta/config.
"""

import httpx
import pytest

from src.core.config import settings
from src.services import turnstile

REGISTER = "/api/v1/auth/register"
BODY = {"username": "botcheck", "password": "secret-pass-1", "accept_terms": True}


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setattr(settings, "TURNSTILE_SITE_KEY", "site-key")
    monkeypatch.setattr(settings, "TURNSTILE_SECRET_KEY", "secret-key")


def test_without_keys_the_sign_up_needs_no_token(client):
    assert client.post(REGISTER, json=BODY).status_code == 201
    assert client.get("/api/v1/beta/config").json()["turnstile_site_key"] is None


def test_with_keys_only_a_confirmed_token_signs_up(client, keys, monkeypatch):
    seen: list[tuple[str, str | None]] = []

    async def cloudflare(token, remote_ip, client=None):
        seen.append((token, remote_ip))
        return token == "good"

    monkeypatch.setattr(turnstile, "verify", cloudflare)
    assert client.get("/api/v1/beta/config").json()["turnstile_site_key"] == "site-key"
    missing = client.post(REGISTER, json=BODY)
    assert missing.status_code == 400 and missing.json()["detail"]["code"] == "captcha_failed"
    bad = client.post(REGISTER, json={**BODY, "captcha_token": "forged"})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "captcha_failed"
    assert client.post(REGISTER, json={**BODY, "captcha_token": "good"}).status_code == 201
    assert [token for token, _ in seen] == ["", "forged", "good"]


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_verify_asks_cloudflare_and_fails_closed(keys):
    sent: list[bytes] = []

    def ok(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        return httpx.Response(200, json={"success": True})

    async with _client(ok) as cf:
        assert await turnstile.verify("tok", "203.0.113.9", client=cf) is True
    assert b"secret=secret-key" in sent[0] and b"response=tok" in sent[0] and b"remoteip=203.0.113.9" in sent[0]

    async with _client(lambda request: httpx.Response(200, json={"success": False})) as cf:
        assert await turnstile.verify("tok", None, client=cf) is False

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable")

    async with _client(down) as cf:
        assert await turnstile.verify("tok", None, client=cf) is False  # an outage is not an open door
    assert await turnstile.verify("", None) is False
