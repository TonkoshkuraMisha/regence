"""
Sign-in with Lichess (task 55.2, src/services/lichess_oauth.py, src/api/oauth.py) against a fake Lichess
(httpx.MockTransport in place of lichess.org), through the client's real HTTP path. The mini-spec's invariants and
failure scenarios (docs/RESEARCH.md, "Sign-in with Lichess: mini-spec (task 55.1)"), each a test here:

- off by default; the start goes to Lichess with no scope, PKCE S256 and this browser's state cookie;
- a new player completes the same sign-up form (no e-mail; a child through the guardian), then signs in directly;
- the access token is revoked at once and appears in no Redis value and no log line; every request names us;
- refusals: cancel, a foreign or missing state (Lichess never called), a repeated callback, Lichess down, slow, a
  5xx, no JSON, a 429 (which pauses the start for a minute), a revoked token, an answer without an id, a closed
  account, an account with two-factor sign-in; a failed revocation does not fail the sign-in;
- linking from the settings: only signed in; the same Lichess account again is a no-op; one linked to another player is
  refused; a password change between the start and the callback voids the link;
- unlinking keeps a way in; two sign-ups of one Lichess account - the second is told to sign in; the identity is in the
  export and is erased with the account; a password change unlinks Lichess too (rule 22.12).
"""

import logging
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select

from src.core.config import settings
from src.core.security import create_user_token, get_password_hash
from src.db import redis as redis_module
from src.models.oauth import OAuthIdentity
from src.models.user import User
from src.services import account, auth_sessions, lichess_oauth, oauth_flow

API = "/api/v1/auth/oauth"
LICHESS = "https://lichess.fake"
SITE = "https://regence.test"
ACCESS_TOKEN = "fake-access-token-of-the-test"
PASSWORD = "Correct-horse-battery-9"
GUARDIAN_CODE = "guardian-code-42"


class FakeLichess:
    """The three endpoints of the flow; a test sets what each answers and reads what was asked."""

    def __init__(self):
        self.token: tuple[int, object] = (200, {"token_type": "Bearer", "access_token": ACCESS_TOKEN,
                                                 "expires_in": 31536000})
        self.account: tuple[int, object] = (200, {"id": "knightrider", "username": "KnightRider"})
        self.revoke_status = 204
        self.fail: type[Exception] | None = None
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail is not None:
            raise self.fail("boom", request=request)
        if request.method == "POST" and request.url.path == "/api/token":
            status, body = self.token
        elif request.method == "GET" and request.url.path == "/api/account":
            status, body = self.account
        elif request.method == "DELETE" and request.url.path == "/api/token":
            return httpx.Response(self.revoke_status)
        else:
            return httpx.Response(404)
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    def paths(self) -> list[str]:
        return [f"{r.method} {r.url.path}" for r in self.requests]


@pytest.fixture
def lichess(monkeypatch):
    monkeypatch.setattr(settings, "LICHESS_OAUTH_ENABLED", True)
    monkeypatch.setattr(settings, "LICHESS_OAUTH_URL", LICHESS)
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", SITE)
    fake = FakeLichess()
    monkeypatch.setattr(lichess_oauth, "_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake.handle), timeout=1))
    return fake


def _start(client, next_path: str = "/puzzles") -> str:
    response = client.get(f"{API}/lichess/start", params={"next": next_path}, follow_redirects=False)
    assert response.status_code == 303, response.text
    location = urlparse(response.headers["location"])
    query = parse_qs(location.query, keep_blank_values=True)
    assert f"{location.scheme}://{location.netloc}{location.path}" == f"{LICHESS}/oauth"
    assert query["scope"] == [""] and query["code_challenge_method"] == ["S256"]
    assert query["client_id"] == ["regence"] and query["redirect_uri"] == [f"{SITE}{lichess_oauth.CALLBACK_PATH}"]
    assert response.cookies.get(lichess_oauth.STATE_COOKIE) == query["state"][0]
    return query["state"][0]


def _callback(client, state: str, **params):
    return client.get(f"{API}/lichess/callback", params={"code": "the-code", "state": state, **params},
                      follow_redirects=False)


def _query(response) -> dict[str, list[str]]:
    return parse_qs(urlparse(response.headers["location"]).query)


def _error(response) -> str:
    query = _query(response)
    assert query.get("oauth_provider") == ["lichess"]
    return query["oauth_error"][0]


def test_off_by_default(client):
    assert settings.LICHESS_OAUTH_ENABLED is False
    assert client.get("/api/v1/beta/config").json()["lichess_sign_in"] is False
    response = client.get(f"{API}/lichess/start", follow_redirects=False)
    assert _error(response) == "oauth_off"


async def test_new_player_signs_up_then_signs_in_directly(client, lichess, db_session, caplog):
    caplog.set_level(logging.DEBUG)
    assert client.get("/api/v1/beta/config").json()["lichess_sign_in"] is True
    state = _start(client)
    response = _callback(client, state)
    token = _query(response)["oauth_signup"][0]
    assert _query(response)["oauth_provider"] == ["lichess"]
    assert response.cookies.get(lichess_oauth.SIGNUP_COOKIE) == token
    assert client.get(f"{API}/lichess/signup/{token}").json() == {"username": "KnightRider", "email": None}

    # The token exchange: PKCE verifier, the code, our client id, and a User-Agent that names the site.
    exchange = lichess.requests[0]
    form = parse_qs(exchange.content.decode())
    assert form["grant_type"] == ["authorization_code"] and form["code"] == ["the-code"] and form["code_verifier"]
    assert all(r.headers["user-agent"] == f"Regence (+{SITE})" for r in lichess.requests)
    # Revoked at once with the token itself.
    assert lichess.paths() == ["POST /api/token", "GET /api/account", "DELETE /api/token"]
    assert lichess.requests[2].headers["authorization"] == f"Bearer {ACCESS_TOKEN}"

    done = client.post(f"{API}/lichess/signup", json={"token": token, "username": "knightrider", "accept_terms": True})
    assert done.status_code == 200, done.text
    assert done.json()["next"] == "/puzzles" and done.cookies.get(auth_sessions.REFRESH_COOKIE)
    user = (await db_session.execute(select(User).where(User.username == "knightrider"))).scalar_one()
    assert user.email is None
    identity = (await db_session.execute(select(OAuthIdentity))).scalar_one()
    assert (identity.provider, identity.subject, identity.user_id) == ("lichess", "knightrider", user.id)

    again = _callback(client, _start(client, next_path="/clubs"))
    assert again.headers["location"] == f"{SITE}/clubs"
    assert again.cookies.get(auth_sessions.REFRESH_COOKIE)

    # The access token is nowhere: not in Redis, not in the logs.
    stored = redis_module.redis_client.kv  # the test Redis keeps every string value here
    assert stored and not any(ACCESS_TOKEN in str(value) for value in stored.values())
    assert ACCESS_TOKEN not in caplog.text


async def test_a_child_signs_up_through_the_guardian(client, lichess, db_session):
    token = _query(_callback(client, _start(client)))["oauth_signup"][0]
    unguarded = client.post(f"{API}/lichess/signup", json={
        "token": token, "username": "kiddo", "accept_terms": True, "under_16": True})
    assert unguarded.status_code in (400, 422)
    done = client.post(f"{API}/lichess/signup", json={
        "token": token, "username": "kiddo", "accept_terms": True, "under_16": True, "guardian_consent": True,
        "guardian_code": "guardian-code-42"})
    assert done.status_code == 200, done.text
    user = (await db_session.execute(select(User).where(User.username == "kiddo"))).scalar_one()
    assert user.kid_mode and user.email is None


def test_the_suggested_name_follows_the_name_rules():
    assert lichess_oauth.suggest_username("Magnus_C") == "Magnus_C"
    assert lichess_oauth.suggest_username("12") == ""
    assert lichess_oauth.suggest_username("x" * 40) == "x" * 30


async def test_refusals_never_reach_lichess_without_this_browsers_state(client, lichess):
    assert _error(_callback(client, _start(client), error="access_denied")) == "oauth_cancelled"
    state = _start(client)
    client.cookies.set(lichess_oauth.STATE_COOKIE, "someone-elses-state", path=oauth_flow.COOKIE_PATH)
    assert _error(_callback(client, state)) == "oauth_failed"
    client.cookies.set(lichess_oauth.STATE_COOKIE, "never-started", path=oauth_flow.COOKIE_PATH)
    assert _error(_callback(client, "never-started")) == "oauth_expired"
    assert lichess.requests == []


async def test_a_repeated_callback_finds_nothing(client, lichess):
    state = _start(client)
    assert "oauth_signup" in _query(_callback(client, state))
    client.cookies.set(lichess_oauth.STATE_COOKIE, state, path=oauth_flow.COOKIE_PATH)
    assert _error(_callback(client, state)) == "oauth_expired"


@pytest.mark.parametrize("break_it", [
    lambda fake: setattr(fake, "token", (500, {"error": "down"})),
    lambda fake: setattr(fake, "token", (400, {"error": "invalid_grant"})),  # a replayed or used code
    lambda fake: setattr(fake, "token", (200, "<html>not json</html>")),
    lambda fake: setattr(fake, "token", (200, {"token_type": "Bearer"})),  # no access token
    lambda fake: setattr(fake, "account", (401, {"error": "No such token"})),  # revoked before the read
    lambda fake: setattr(fake, "account", (200, {"username": "nobody"})),  # no id
    lambda fake: setattr(fake, "account", (200, ["not", "an", "object"])),
    lambda fake: setattr(fake, "fail", httpx.ConnectTimeout),
    lambda fake: setattr(fake, "fail", httpx.ConnectError),
])
async def test_lichess_failing_is_a_failed_sign_in(client, lichess, db_session, break_it):
    break_it(lichess)
    assert _error(_callback(client, _start(client))) == "oauth_failed"
    assert (await db_session.execute(select(OAuthIdentity))).scalars().all() == []


async def test_the_token_is_revoked_even_when_the_account_read_fails(client, lichess):
    lichess.account = (500, {"error": "down"})
    assert _error(_callback(client, _start(client))) == "oauth_failed"
    assert lichess.paths()[-1] == "DELETE /api/token"


async def test_a_failed_revocation_does_not_fail_the_sign_in(client, lichess):
    lichess.revoke_status = 500
    assert "oauth_signup" in _query(_callback(client, _start(client)))


async def test_a_429_pauses_the_sign_in_for_a_minute(client, lichess, monkeypatch):
    pauses: list[int | None] = []
    real_set = redis_module.redis_client.set

    async def watched_set(name, value, ex=None, **kwargs):
        if name == lichess_oauth.PAUSE_KEY:
            pauses.append(ex)
        return await real_set(name, value, ex=ex, **kwargs)

    monkeypatch.setattr(redis_module.redis_client, "set", watched_set)
    lichess.token = (429, {"error": "rate limited"})
    assert _error(_callback(client, _start(client))) == "oauth_failed"
    assert pauses == [60]  # Lichess's terms: a full minute
    assert await redis_module.redis_client.exists(lichess_oauth.PAUSE_KEY)
    paused = client.get(f"{API}/lichess/start", follow_redirects=False)
    assert _error(paused) == "oauth_busy"
    await redis_module.redis_client.delete(lichess_oauth.PAUSE_KEY)  # the minute has passed
    _start(client)


async def test_a_closed_or_two_factor_account_does_not_sign_in(client, lichess, db_session, test_user_1):
    db_session.add(OAuthIdentity(provider="lichess", subject="knightrider", user_id=test_user_1.id))
    test_user_1.deletion_requested_at = test_user_1.created_at
    await db_session.commit()
    assert _error(_callback(client, _start(client))) == "oauth_account_closed"
    test_user_1.deletion_requested_at = None
    test_user_1.totp_enabled_at = test_user_1.created_at
    await db_session.commit()
    assert _error(_callback(client, _start(client))) == "two_factor_use_password"


async def _owned(db, *users: User) -> None:
    """The players know their password (the fixtures' hash is a placeholder)."""
    for user in users:
        user.hashed_password = get_password_hash(PASSWORD)
    await db.commit()


def _link(client, user: User, next_path: str = "/settings", proof: dict | None = None) -> str:
    response = client.post(f"{API}/lichess/link", params={"next": next_path},
                           json={"password": PASSWORD} if proof is None else proof,
                           headers={"Authorization": f"Bearer {create_user_token(user)}"})
    assert response.status_code == 200, response.text
    query = parse_qs(urlparse(response.json()["url"]).query, keep_blank_values=True)
    assert response.cookies.get(lichess_oauth.STATE_COOKIE) == query["state"][0]
    return query["state"][0]


async def test_linking_from_the_settings(client, lichess, db_session, test_user_1, test_user_2):
    await _owned(db_session, test_user_1, test_user_2)
    assert client.post(f"{API}/lichess/link", json={"password": PASSWORD}).status_code == 401
    response = _callback(client, _link(client, test_user_1))
    assert response.headers["location"] == f"{SITE}/settings?oauth_linked=lichess"
    assert not response.cookies.get(auth_sessions.REFRESH_COOKIE)  # a link signs nobody in
    identity = (await db_session.execute(select(OAuthIdentity))).scalar_one()
    assert (identity.subject, identity.user_id) == ("knightrider", test_user_1.id)

    again = _callback(client, _link(client, test_user_1))
    assert "oauth_linked" in _query(again)
    taken = _callback(client, _link(client, test_user_2))
    assert _error(taken) == "oauth_identity_taken"
    assert len((await db_session.execute(select(OAuthIdentity))).scalars().all()) == 1


async def test_a_session_alone_does_not_link(client, lichess, db_session, test_user_1):
    """A stolen access token must not add a way in that "sign out everywhere" keeps: the password is asked."""
    await _owned(db_session, test_user_1)
    headers = {"Authorization": f"Bearer {create_user_token(test_user_1)}"}
    for proof in ({}, {"password": "not-the-password"}):
        refused = client.post(f"{API}/lichess/link", json=proof, headers=headers)
        assert refused.status_code == 400 and refused.json()["detail"]["code"] == "wrong_current_password"
    assert lichess.requests == [] and not refused.cookies.get(lichess_oauth.STATE_COOKIE)


async def test_a_childs_account_links_only_with_the_guardian_code(client, lichess, db_session, test_user_1):
    await _owned(db_session, test_user_1)
    test_user_1.kid_guardian_hash = get_password_hash(GUARDIAN_CODE)
    await db_session.commit()
    headers = {"Authorization": f"Bearer {create_user_token(test_user_1)}"}
    refused = client.post(f"{API}/lichess/link", json={"password": PASSWORD}, headers=headers)
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "guardian_code_wrong"
    assert "oauth_linked" in _query(_callback(client, _link(client, test_user_1, proof={"guardian_code": GUARDIAN_CODE})))


async def test_a_password_change_between_start_and_callback_voids_the_link(client, lichess, db_session, test_user_1):
    await _owned(db_session, test_user_1)
    state = _link(client, test_user_1)
    changed = client.post("/api/v1/auth/change-password",
                          headers={"Authorization": f"Bearer {create_user_token(test_user_1)}"},
                          json={"current_password": PASSWORD, "new_password": "Another-secret-77"})
    assert changed.status_code == 200, changed.text
    assert _error(_callback(client, state)) == "oauth_expired"
    assert (await db_session.execute(select(OAuthIdentity))).scalars().all() == []


async def test_unlinking_keeps_a_way_in(client, lichess, db_session, test_user_1):
    test_user_1.email = None
    db_session.add(OAuthIdentity(provider="lichess", subject="knightrider", user_id=test_user_1.id))
    await db_session.commit()
    headers = {"Authorization": f"Bearer {create_user_token(test_user_1)}"}
    listed = client.get(f"{API}/identities", headers=headers).json()
    assert listed["lichess"] is True and [i["provider"] for i in listed["identities"]] == ["lichess"]
    refused = client.delete(f"{API}/identities/lichess", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "oauth_last_method"
    assert refused.json()["detail"]["params"] == {"provider": "Lichess"}

    db_session.add(OAuthIdentity(provider="google", subject="g-1", user_id=test_user_1.id))  # another way in
    await db_session.commit()
    assert client.delete(f"{API}/identities/lichess", headers=headers).status_code == 204
    remaining = (await db_session.execute(select(OAuthIdentity.provider))).scalars().all()
    assert remaining == ["google"]


async def test_two_signups_of_one_lichess_account(client, lichess, db_session):
    first = _query(_callback(client, _start(client)))["oauth_signup"][0]
    second = _query(_callback(client, _start(client)))["oauth_signup"][0]
    done = client.post(f"{API}/lichess/signup", json={"token": first, "username": "rider_one", "accept_terms": True},
                       cookies={lichess_oauth.SIGNUP_COOKIE: first})
    assert done.status_code == 200, done.text
    late = client.post(f"{API}/lichess/signup", json={"token": second, "username": "rider_two", "accept_terms": True},
                       cookies={lichess_oauth.SIGNUP_COOKIE: second})
    assert late.status_code == 409 and late.json()["detail"]["code"] == "oauth_already_registered"
    assert (await db_session.execute(select(User).where(User.username == "rider_two"))).scalar_one_or_none() is None


async def test_export_erase_and_a_password_change_unlink_lichess(client, db_session, test_user_1, monkeypatch):
    await _owned(db_session, test_user_1)
    db_session.add_all([OAuthIdentity(provider="lichess", subject="knightrider", user_id=test_user_1.id),
                        OAuthIdentity(provider="google", subject="g-1", user_id=test_user_1.id)])
    await db_session.commit()
    exported = (await account.export_data(db_session, test_user_1))["sign_in_identities"]
    assert [i["provider"] for i in exported] == ["lichess", "google"]
    # The real route of a password change (rule 22.12): every provider is unlinked, Lichess too.
    changed = client.post("/api/v1/auth/change-password",
                          headers={"Authorization": f"Bearer {create_user_token(test_user_1)}"},
                          json={"current_password": PASSWORD, "new_password": "Another-secret-77"})
    assert changed.status_code == 200, changed.text
    assert (await db_session.execute(select(OAuthIdentity))).scalars().all() == []

    db_session.add(OAuthIdentity(provider="lichess", subject="knightrider", user_id=test_user_1.id))
    await db_session.commit()
    await account.anonymise(db_session, test_user_1)
    assert (await db_session.execute(select(OAuthIdentity))).scalars().all() == []
