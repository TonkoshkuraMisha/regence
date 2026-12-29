"""
Sign-in with Google (task 23.4, src/services/google_oauth.py, src/api/oauth.py) against a fake Google: ID tokens are
signed with a test RSA key and the token endpoint is replaced, so the real verification (signature, audience, issuer,
expiry, nonce) runs. Covered: off without the client settings; the start redirect with state, nonce and PKCE and the state
cookie; a new player completes the sign-up (name, consent) and keeps Google's verified e-mail; the next sign-in is direct
with the refresh cookie; a verified e-mail of an existing player links the account; refusals - a foreign state, an
expired start, a wrong nonce, a closed account, the cancel button; unlinking needs a confirmed e-mail; the identity is
in the export and is erased with the account.
"""

import re
import time
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from src.core.config import settings
from src.core.security import create_user_token
from src.models.oauth import OAuthIdentity
from src.models.user import User
from src.services import account, auth_sessions, google_oauth

API = "/api/v1/auth/oauth"
CLIENT_ID = "test-client.apps.googleusercontent.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_real_exchange = google_oauth._exchange   # the fixture replaces it; one test needs the real one


@pytest.fixture
def google(monkeypatch):
    """Google set up, with a fake token endpoint that returns whatever id_token the test puts in reply."""
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "secret")
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://regence.test")
    monkeypatch.setattr(google_oauth, "_signing_key", lambda token: KEY.public_key())
    reply: dict = {}

    async def exchange(code, verifier):
        assert code == "the-code" and verifier
        return {"id_token": reply["id_token"]}

    monkeypatch.setattr(google_oauth, "_exchange", exchange)
    return reply


def _id_token(nonce: str, sub: str = "g-123", email: str = "ann@example.org", verified: bool = True, **extra) -> str:
    now = int(time.time())
    claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": sub, "iat": now, "exp": now + 600,
              "nonce": nonce, "email": email, "email_verified": verified, "given_name": "Ann", **extra}
    return jwt.encode(claims, KEY, algorithm="RS256")


async def _start(client, db_session=None, next_path: str = "/puzzles") -> tuple[str, str]:
    """Run the start: (state, nonce) from the redirect to Google."""
    response = client.get(f"{API}/google/start", params={"next": next_path}, follow_redirects=False)
    assert response.status_code == 303
    query = parse_qs(urlparse(response.headers["location"]).query)
    assert query["client_id"] == [CLIENT_ID] and query["code_challenge_method"] == ["S256"]
    assert response.cookies.get(google_oauth.STATE_COOKIE) == query["state"][0]
    return query["state"][0], query["nonce"][0]


def _callback(client, state: str):
    return client.get(f"{API}/google/callback", params={"code": "the-code", "state": state}, follow_redirects=False)


def _signup_token(response) -> str:
    location = urlparse(response.headers["location"])
    return parse_qs(location.query)["oauth_signup"][0]


def test_off_without_the_client_settings(client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "")
    assert client.get("/api/v1/beta/config").json()["google_sign_in"] is False
    response = client.get(f"{API}/google/start", follow_redirects=False)
    assert parse_qs(urlparse(response.headers["location"]).query)["oauth_error"] == ["oauth_off"]


async def test_new_player_signs_up_then_signs_in_directly(client, google, db_session, monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_TERMS_CONSENT", True)
    assert client.get("/api/v1/beta/config").json()["google_sign_in"] is True
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    response = _callback(client, state)
    token = _signup_token(response)
    assert client.get(f"{API}/google/signup/{token}").json() == {"username": "Ann", "email": "ann@example.org"}

    assert response.cookies.get(google_oauth.SIGNUP_COOKIE) == token
    elsewhere = client.post(f"{API}/google/signup", json={"token": token, "username": "annie", "accept_terms": True},
                            cookies={google_oauth.SIGNUP_COOKIE: "another-browser"})
    assert elsewhere.status_code == 403
    refused = client.post(f"{API}/google/signup", json={"token": token, "username": "annie", "accept_terms": False})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "terms_not_accepted"
    done = client.post(f"{API}/google/signup", json={"token": token, "username": "annie", "accept_terms": True})
    assert done.status_code == 200 and done.json()["next"] == "/puzzles" and done.json()["access_token"]
    assert done.cookies.get(auth_sessions.REFRESH_COOKIE)
    user = (await db_session.execute(select(User).where(User.username == "annie"))).scalar_one()
    assert user.email == "ann@example.org"
    reused = client.post(f"{API}/google/signup", json={"token": token, "username": "other", "accept_terms": True},
                         cookies={google_oauth.SIGNUP_COOKIE: token})
    assert reused.status_code == 410

    state, nonce = await _start(client, next_path="/clubs")
    google["id_token"] = _id_token(nonce)
    again = _callback(client, state)
    assert again.headers["location"] == "https://regence.test/clubs"
    assert again.cookies.get(auth_sessions.REFRESH_COOKIE)


async def test_a_childs_google_address_is_not_taken_as_the_guardians(client, google, db_session):
    """Task 39.2: a child signing up with Google gets no e-mail on the account - the club consent letters must go to an
    address the guardian binds with the guardian code, not to the child's own mailbox."""
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    token = _signup_token(_callback(client, state))
    done = client.post(f"{API}/google/signup", json={
        "token": token, "username": "kiddo", "accept_terms": True, "under_16": True, "guardian_consent": True,
        "guardian_code": "guardian-code-42"})
    assert done.status_code == 200, done.text
    user = (await db_session.execute(select(User).where(User.username == "kiddo"))).scalar_one()
    assert user.kid_mode and user.email is None


async def test_verified_email_links_an_existing_player(client, google, db_session, test_user_1):
    test_user_1.email = "ann@example.org"
    await db_session.commit()
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    response = _callback(client, state)
    assert response.headers["location"] == "https://regence.test/puzzles"
    identity = (await db_session.execute(select(OAuthIdentity))).scalar_one()
    assert identity.user_id == test_user_1.id and identity.subject == "g-123"


async def test_a_second_google_account_with_the_players_address_is_refused_not_relinked(
        client, google, db_session, test_user_1):
    """Task 39.226 (a): the player is linked to Google account A; account B carries the same confirmed address (a
    recreated Workspace account). B neither signs in nor replaces A - a clear refusal instead of the 500 the unique key
    (user, provider) used to raise."""
    test_user_1.email = "ann@example.org"
    db_session.add(OAuthIdentity(provider="google", subject="g-first", user_id=test_user_1.id))
    await db_session.commit()
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce, sub="g-second")
    response = _callback(client, state)
    assert response.status_code == 303
    assert "oauth_error=oauth_other_account" in response.headers["location"]
    assert not response.cookies.get(auth_sessions.REFRESH_COOKIE)
    identities = (await db_session.execute(select(OAuthIdentity))).scalars().all()
    assert [(i.subject, i.user_id) for i in identities] == [("g-first", test_user_1.id)]


async def test_unverified_email_does_not_link(client, google, db_session, test_user_1):
    test_user_1.email = "ann@example.org"
    await db_session.commit()
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce, verified=False)
    token = _signup_token(_callback(client, state))
    assert client.get(f"{API}/google/signup/{token}").json()["email"] is None


async def test_refusals(client, google, db_session, test_user_1):
    state, nonce = await _start(client)
    google["id_token"] = _id_token("another-nonce")
    assert "oauth_error=oauth_failed" in _callback(client, state).headers["location"]

    state, nonce = await _start(client)
    client.cookies.set(google_oauth.STATE_COOKIE, "someone-elses-state", path="/api/v1/auth/oauth")
    google["id_token"] = _id_token(nonce)
    assert "oauth_error=oauth_failed" in _callback(client, state).headers["location"]

    client.cookies.set(google_oauth.STATE_COOKIE, "never-started", path="/api/v1/auth/oauth")
    assert "oauth_error=oauth_expired" in _callback(client, "never-started").headers["location"]

    cancelled = client.get(f"{API}/google/callback", params={"error": "access_denied", "state": "x"},
                           follow_redirects=False)
    assert "oauth_error=oauth_cancelled" in cancelled.headers["location"]

    test_user_1.email = "ann@example.org"
    test_user_1.deletion_requested_at = datetime.now(UTC)
    await db_session.commit()
    client.cookies.clear()
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    assert "oauth_error=oauth_account_closed" in _callback(client, state).headers["location"]


def test_the_return_path_stays_on_the_site():
    assert google_oauth.safe_next("//evil.example/x") == "/"
    assert google_oauth.safe_next("https://evil.example") == "/"
    assert google_oauth.safe_next("/clubs/3?tab=homework") == "/clubs/3?tab=homework"


async def test_unlink_export_and_erase(client, google, db_session, test_user_1):
    db_session.add(OAuthIdentity(provider="google", subject="g-9", user_id=test_user_1.id))
    await db_session.commit()
    headers = {"Authorization": f"Bearer {create_user_token(test_user_1)}"}
    listed = client.get(f"{API}/identities", headers=headers).json()
    assert [i["provider"] for i in listed["identities"]] == ["google"] and listed["google"] is True
    refused = client.delete(f"{API}/identities/google", headers=headers)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "oauth_last_method"

    assert (await account.export_data(db_session, test_user_1))["sign_in_identities"][0]["provider"] == "google"
    await account.anonymise(db_session, test_user_1)
    assert (await db_session.execute(select(OAuthIdentity))).scalars().all() == []


async def test_unlink_with_a_confirmed_email(client, google, db_session, test_user_1):
    test_user_1.email = "ann@example.org"
    db_session.add(OAuthIdentity(provider="google", subject="g-9", user_id=test_user_1.id))
    await db_session.commit()
    headers = {"Authorization": f"Bearer {create_user_token(test_user_1)}"}
    assert client.delete(f"{API}/identities/google", headers=headers).status_code == 204
    db_session.expire_all()
    assert (await db_session.execute(select(OAuthIdentity))).scalars().all() == []


async def test_an_account_with_two_step_sign_in_is_refused_by_google(client, google, db_session, test_user_1):
    # Google would skip the second step (task 35.13): the player is sent back with a code and no session.
    test_user_1.totp_enabled_at = datetime.now(UTC)
    db_session.add(OAuthIdentity(provider="google", subject="g-2fa", user_id=test_user_1.id))
    await db_session.commit()
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce, sub="g-2fa")
    response = _callback(client, state)
    assert response.status_code == 303
    assert "oauth_error=two_factor_use_password" in response.headers["location"]
    assert auth_sessions.REFRESH_COOKIE not in response.cookies


async def test_the_id_token_is_checked_off_the_event_loop(client, google, monkeypatch):
    """
    Task 39.87: fetching Google's keys is a blocking urllib call (up to its timeout); run on the event loop it stalled every
    live game of the worker. The key lookup now runs on the network pool, where no event loop is running.
    """
    import asyncio

    on_loop: list[bool] = []

    def signing_key(token):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return KEY.public_key()

    monkeypatch.setattr(google_oauth, "_signing_key", signing_key)
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    assert _callback(client, state).status_code in (302, 303, 307)
    assert on_loop == [False]


def test_the_key_fetch_has_a_short_timeout():
    """Task 39.87: the key fetch waits at most HTTP_TIMEOUT_S, not the library's 30 s."""
    google_oauth._jwks.cache_clear()
    try:
        assert google_oauth._jwks().timeout == google_oauth.HTTP_TIMEOUT_S
    finally:
        google_oauth._jwks.cache_clear()


@pytest.mark.parametrize("answer", ["timeout", "not json", "a list", "500"])
async def test_google_unreachable_returns_the_player_with_an_error_not_a_500(client, google, monkeypatch, answer):
    """Task 39.88: a timeout or a broken answer of the token endpoint was a bare 500; it is the oauth_failed return."""
    import httpx

    async def token_endpoint(self, url, *args, **kwargs):
        if answer == "timeout":
            raise httpx.ConnectTimeout("google is slow")
        request = httpx.Request("POST", url)
        if answer == "not json":
            return httpx.Response(200, content=b"<html>", request=request)
        if answer == "a list":
            return httpx.Response(200, json=["id_token"], request=request)
        return httpx.Response(500, json={"error": "internal"}, request=request)

    monkeypatch.setattr(google_oauth, "_exchange", _real_exchange)
    monkeypatch.setattr(httpx.AsyncClient, "post", token_endpoint)
    state, _nonce = await _start(client)
    response = _callback(client, state)
    assert response.status_code == 303
    assert parse_qs(urlparse(response.headers["location"]).query)["oauth_error"] == ["oauth_failed"]


async def test_a_google_sign_up_from_a_banned_players_address_is_reviewed(client, google, db_session):
    """
    Task 39.119 (cold audit 22.12): only the password registration sent ban evasion to a moderator; a marked cheater
    signing up again through Google from the same address went unnoticed. Both channels take the same step now.
    """
    from src.api import fair_play
    from src.models.moderation import Report

    cheater = User(username="old_cheater", hashed_password="x", is_cheater=True)
    db_session.add(cheater)
    await db_session.commit()
    await fair_play.remember_player_ip(cheater.id, "testclient")
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    token = _signup_token(_callback(client, state))
    done = client.post(f"{API}/google/signup", json={"token": token, "username": "fresh_face", "accept_terms": True})
    assert done.status_code == 200, done.text
    new_id = (await db_session.execute(select(User.id).where(User.username == "fresh_face"))).scalar_one()
    reviews = (await db_session.execute(select(Report).where(Report.target_id == new_id))).scalars().all()
    assert [(r.kind, r.context) for r in reviews] == [("cheat_review", f"banned_same_address:{cheater.id}")]


async def test_a_second_sign_up_of_the_same_google_account_is_told_to_sign_in(client, google, db_session):
    """
    Cold audit 22.12 (task 39.121): two tabs passed Google's callback before either finished signing up. The second
    sign-up broke the one-Google-account-one-player key and was told username_taken - a code against its meaning.
    """
    tokens = []
    for _ in range(2):
        state, nonce = await _start(client)
        google["id_token"] = _id_token(nonce)
        tokens.append(_signup_token(_callback(client, state)))
    first = client.post(f"{API}/google/signup", json={"token": tokens[0], "username": "annie", "accept_terms": True},
                        cookies={google_oauth.SIGNUP_COOKIE: tokens[0]})
    assert first.status_code == 200, first.text
    second = client.post(f"{API}/google/signup", json={"token": tokens[1], "username": "annie2", "accept_terms": True},
                         cookies={google_oauth.SIGNUP_COOKIE: tokens[1]})
    assert second.status_code == 409 and second.json()["detail"]["code"] == "oauth_already_registered"


async def test_a_sign_up_meeting_a_taken_address_at_its_write_is_told_email_taken(client, google, db_session,
                                                                                  test_user_1, monkeypatch):
    """Task 39.121: the address was free when checked and taken before the account was written (the race itself is
    proved on PostgreSQL in tests/integration/test_google_signup_races.py); the refusal names the address."""
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    token = _signup_token(_callback(client, state))
    test_user_1.email = "ann@example.org"
    await db_session.commit()

    async def checked_before_the_other_write(db, email):
        return email

    monkeypatch.setattr(google_oauth, "free_email", checked_before_the_other_write)
    refused = client.post(f"{API}/google/signup", json={"token": token, "username": "annie", "accept_terms": True},
                          cookies={google_oauth.SIGNUP_COOKIE: token})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "email_taken"


async def test_a_second_tab_meeting_its_google_address_at_the_write_is_told_to_sign_in(client, google, db_session,
                                                                                       monkeypatch):
    """
    Review of 39.121: in the real race the second tab's address check runs before the first tab commits, and its account
    meets the first one's address - Google's own - before the Google key. It is still told to sign in with Google.
    """
    tokens = []
    for _ in range(2):
        state, nonce = await _start(client)
        google["id_token"] = _id_token(nonce)
        tokens.append(_signup_token(_callback(client, state)))
    first = client.post(f"{API}/google/signup", json={"token": tokens[0], "username": "annie", "accept_terms": True},
                        cookies={google_oauth.SIGNUP_COOKIE: tokens[0]})
    assert first.status_code == 200, first.text

    async def checked_before_the_first_commit(db, email):
        return email

    monkeypatch.setattr(google_oauth, "free_email", checked_before_the_first_commit)
    second = client.post(f"{API}/google/signup", json={"token": tokens[1], "username": "annie2", "accept_terms": True},
                         cookies={google_oauth.SIGNUP_COOKIE: tokens[1]})
    assert second.status_code == 409 and second.json()["detail"]["code"] == "oauth_already_registered"


# --- Task 39.117 (cold audit 22.12, owner decision 22.12.2026): a change of the sign-in secrets unlinks Google -------

OWNER_PASSWORD = "owner-pass-1"


async def _linked_by_address(client, google, db_session, user, monkeypatch) -> list:
    """The player (a password, a confirmed address) signs in with Google: Google is linked by the address. Returns the
    letters the site sends from then on."""
    from src.core.security import get_password_hash
    from src.services import mailer

    letters: list = []

    async def capture(to, subject, body):
        letters.append((to, subject, body))

    monkeypatch.setattr(mailer, "send", capture)
    user.email, user.hashed_password = "ann@example.org", get_password_hash(OWNER_PASSWORD)
    await db_session.commit()
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    _callback(client, state)
    assert (await db_session.execute(select(OAuthIdentity))).scalar_one().user_id == user.id
    return letters


async def _google_links(db_session) -> list:
    db_session.expire_all()
    return list((await db_session.execute(select(OAuthIdentity))).scalars().all())


async def test_a_password_change_unlinks_google(client, google, db_session, test_user_1, token_user_1, monkeypatch):
    """
    An intruder who once bound their address and signed in with Google kept that way in after the owner changed the
    password: nothing removed the link. The owner chose to unlink (22.12.2026); signing in with Google again links it
    back only through the address the account has then.
    """
    await _linked_by_address(client, google, db_session, test_user_1, monkeypatch)
    changed = client.post("/api/v1/auth/change-password", headers={"Authorization": f"Bearer {token_user_1}"},
                          json={"current_password": OWNER_PASSWORD, "new_password": "another-strong-pass-77"})
    assert changed.status_code == 200, changed.text
    assert await _google_links(db_session) == []


async def test_a_reset_unlinks_google(client, google, db_session, test_user_1, monkeypatch):
    letters = await _linked_by_address(client, google, db_session, test_user_1, monkeypatch)
    asked = client.post("/api/v1/account/password-reset", json={"email": "ann@example.org", "language": "en"})
    assert asked.status_code == 202
    token = parse_qs(urlparse(re.search(r"https?://\S+", letters[-1][2]).group(0)).query)["token"][0]
    assert client.post("/api/v1/account/password-reset/confirm",
                       json={"token": token, "new_password": "brand-new-pass-77"}).status_code == 204
    assert await _google_links(db_session) == []


async def test_a_replaced_address_unlinks_google(client, google, db_session, test_user_1, token_user_1, monkeypatch):
    letters = await _linked_by_address(client, google, db_session, test_user_1, monkeypatch)
    asked = client.post("/api/v1/account/email", headers={"Authorization": f"Bearer {token_user_1}"},
                        json={"email": "new@example.org", "password": OWNER_PASSWORD, "language": "en"})
    assert asked.status_code == 202, asked.text
    token = parse_qs(urlparse(re.search(r"https?://\S+", letters[-1][2]).group(0)).query)["token"][0]
    assert client.post("/api/v1/account/email/verify", json={"token": token}).status_code == 200
    assert await _google_links(db_session) == []


async def test_an_unlinked_address_unlinks_google(client, google, db_session, test_user_1, token_user_1, monkeypatch):
    await _linked_by_address(client, google, db_session, test_user_1, monkeypatch)
    removed = client.post("/api/v1/account/email/remove", headers={"Authorization": f"Bearer {token_user_1}"},
                          json={"password": OWNER_PASSWORD})
    assert removed.status_code == 204, removed.text
    assert await _google_links(db_session) == []


async def test_after_the_address_is_replaced_the_old_google_account_cannot_link_again(client, google, db_session,
                                                                                      test_user_1, token_user_1,
                                                                                      monkeypatch):
    """What closes the way in for good: the owner takes the address back, and Google's address matches nobody now."""
    letters = await _linked_by_address(client, google, db_session, test_user_1, monkeypatch)
    client.post("/api/v1/account/email", headers={"Authorization": f"Bearer {token_user_1}"},
                json={"email": "new@example.org", "password": OWNER_PASSWORD, "language": "en"})
    token = parse_qs(urlparse(re.search(r"https?://\S+", letters[-1][2]).group(0)).query)["token"][0]
    assert client.post("/api/v1/account/email/verify", json={"token": token}).status_code == 200
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)                      # the same Google account, ann@example.org
    assert "oauth_signup=" in _callback(client, state).headers["location"]   # a new sign-up, not this account
    assert await _google_links(db_session) == []


async def test_after_a_password_change_google_links_again_only_through_the_accounts_address(
        client, google, db_session, test_user_1, token_user_1, monkeypatch):
    """
    Review of 39.117, pinned on purpose: the password change unlinks Google, but while the account's address is still
    Google's, signing in with Google links it again - the owner's own way back. An intruder whose address is still on
    the account gets back in the same way, so recovering an account means taking the address back (the test above).
    """
    await _linked_by_address(client, google, db_session, test_user_1, monkeypatch)
    player_id = test_user_1.id
    client.post("/api/v1/auth/change-password", headers={"Authorization": f"Bearer {token_user_1}"},
                json={"current_password": OWNER_PASSWORD, "new_password": "another-strong-pass-77"})
    assert await _google_links(db_session) == []
    state, nonce = await _start(client)
    google["id_token"] = _id_token(nonce)
    assert _callback(client, state).headers["location"] == "https://regence.test/puzzles"
    assert [link.user_id for link in await _google_links(db_session)] == [player_id]


async def test_a_guardian_unlinking_a_childs_address_keeps_google(db_session, test_user_1):
    """Review of 39.117: a child's account made with Google knows no password; unlinking the guardian's address with
    the guardian code must not take Google away too, or nothing could sign in to it."""
    from src.core.security import get_password_hash
    from src.services import email_links

    test_user_1.email, test_user_1.kid_guardian_hash = "guardian@example.org", get_password_hash("guardian-code-42")
    db_session.add(OAuthIdentity(provider=google_oauth.PROVIDER, subject="g-child", user_id=test_user_1.id))
    await db_session.commit()
    await email_links.remove_address(db_session, test_user_1)
    assert [link.subject for link in await _google_links(db_session)] == ["g-child"]
