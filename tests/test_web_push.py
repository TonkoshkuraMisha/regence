"""
Web Push (task 24.2, src/services/web_push.py): the config route gives the public key derived from the installation's
key (null while push is off), a browser's subscription is stored, moved to another player and forgotten, a delivered
notification of PUSH_KINDS is queued as a push (other kinds and an installation without a key are not), sending reaches
every subscription and deletes the ones the push service says are gone, and the message carries no text. The client has
a text template for every push kind.
"""

import base64
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from py_vapid import Vapid02
from pywebpush import WebPushException
from sqlalchemy import select

from src.core.config import settings
from src.models.push import PushSubscription
from src.services import account, notifications, web_push

API = "/api/v1/push"
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc"
KEYS = {"p256dh": "BPublicKeyOfTheBrowser", "auth": "secret"}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _key() -> str:
    vapid = Vapid02()
    vapid.generate_keys()
    raw = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@pytest.fixture
def push_on(monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUSH_PRIVATE_KEY", _key())


def test_config_is_null_while_push_is_off(client, monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUSH_PRIVATE_KEY", "")
    assert client.get(f"{API}/config").json() == {"public_key": None}


def test_config_gives_the_public_key(client, push_on):
    key = client.get(f"{API}/config").json()["public_key"]
    raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    assert len(raw) == 65 and raw[0] == 4  # an uncompressed P-256 point, as applicationServerKey wants


async def test_subscribe_move_and_unsubscribe(client, push_on, token_user_1, token_user_2, test_user_2, db_session):
    body = {"endpoint": ENDPOINT, "keys": KEYS}
    assert client.post(f"{API}/subscriptions", json=body, headers=_auth(token_user_1)).status_code == 204
    assert client.post(f"{API}/subscriptions", json=body, headers=_auth(token_user_2)).status_code == 204
    rows = (await db_session.execute(select(PushSubscription))).scalars().all()
    assert len(rows) == 1 and rows[0].user_id == test_user_2.id

    removed = client.post(f"{API}/subscriptions/remove", json={"endpoint": ENDPOINT}, headers=_auth(token_user_2))
    assert removed.status_code == 204
    db_session.expire_all()
    assert (await db_session.execute(select(PushSubscription))).scalars().all() == []


@pytest.mark.parametrize("endpoint", [
    "https://10.0.0.5/push",  # a private address: the worker would call into the server's own network
    "https://127.0.0.1/push",
    "https://[::1]/push",
    "https://push.example.org/send/abc",  # not a browser push service
    "https://fcm.googleapis.com.evil.example/x",  # the known name as a prefix of another host
    "https://evilfcm.googleapis.com/x",  # a look-alike, not a subdomain
    "https://fcm.googleapis.com:8443/x",  # another port
    "https://user:pw@fcm.googleapis.com/x",
    "http://fcm.googleapis.com/x",
])
def test_only_browser_push_services_are_accepted(client, push_on, token_user_1, endpoint):
    """Task 39.17: the worker POSTs to the endpoint, so it must be a browser's push service, never any https host."""
    refused = client.post(f"{API}/subscriptions", json={"endpoint": endpoint, "keys": KEYS}, headers=_auth(token_user_1))
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "push_subscription_invalid"


@pytest.mark.parametrize("endpoint", [
    "https://fcm.googleapis.com/fcm/send/abc", "https://updates.push.services.mozilla.com/wpush/v2/abc",
    "https://web.push.apple.com/abc", "https://wns2-db5p.notify.windows.com/w/?token=abc",
])
def test_the_browser_push_services_are_accepted(endpoint):
    assert web_push.endpoint_allowed(endpoint)


async def test_a_stored_endpoint_outside_the_push_services_is_skipped_and_deleted(push_on, db_session, test_user_1):
    """A subscription stored before the check is never called; the row goes."""
    db_session.add(PushSubscription(user_id=test_user_1.id, endpoint="https://10.0.0.5/push", p256dh="p", auth="a"))
    await db_session.commit()
    called = []
    sent = await web_push.send(db_session, test_user_1.id, {"id": 1, "kind": "correspondence_move", "payload": {}},
                               sender=lambda row, data: called.append(row.endpoint))
    assert sent == 0 and called == []
    db_session.expire_all()
    assert (await db_session.execute(select(PushSubscription))).scalars().all() == []


def test_bad_subscriptions_are_refused(client, push_on, token_user_1, monkeypatch):
    plain = client.post(f"{API}/subscriptions", json={"endpoint": "http://push.example.org/x", "keys": KEYS},
                        headers=_auth(token_user_1))
    assert plain.status_code == 400 and plain.json()["detail"]["code"] == "push_subscription_invalid"
    monkeypatch.setattr(settings, "WEB_PUSH_PRIVATE_KEY", "")
    off = client.post(f"{API}/subscriptions", json={"endpoint": ENDPOINT, "keys": KEYS}, headers=_auth(token_user_1))
    assert off.status_code == 409 and off.json()["detail"]["code"] == "push_off"


async def test_only_push_kinds_are_queued(push_on, test_user_1, published_pushes):
    await notifications.deliver(test_user_1.id, {"id": 1, "kind": "correspondence_move", "payload": {"game_id": 3}})
    await notifications.deliver(test_user_1.id, {"id": 2, "kind": "rematch", "payload": {}})
    assert published_pushes == [(test_user_1.id, {"id": 1, "kind": "correspondence_move", "payload": {"game_id": 3}})]


async def test_nothing_is_queued_while_push_is_off(monkeypatch, test_user_1, published_pushes):
    monkeypatch.setattr(settings, "WEB_PUSH_PRIVATE_KEY", "")
    await notifications.deliver(test_user_1.id, {"id": 1, "kind": "correspondence_move", "payload": {}})
    assert published_pushes == []


async def test_send_reaches_every_browser_and_drops_gone_ones(push_on, test_user_1, db_session):
    db_session.add_all([PushSubscription(user_id=test_user_1.id, endpoint=f"{ENDPOINT}/{n}", **KEYS) for n in (1, 2, 3)])
    await db_session.commit()
    seen: list[tuple[str, dict]] = []

    def sender(row, data):
        seen.append((row.endpoint, json.loads(data)))
        if row.endpoint.endswith("/2"):
            raise WebPushException("gone", response=SimpleNamespace(status_code=410))
        if row.endpoint.endswith("/3"):
            raise WebPushException("busy", response=SimpleNamespace(status_code=503))

    notification = {"id": 9, "kind": "club_assignment", "payload": {"club_id": 4, "club": "Juniors", "title": "Pins"},
                    "created_at": "2026-11-29T10:00:00+00:00", "read": False}
    assert await web_push.send(db_session, test_user_1.id, notification, sender=sender) == 1
    assert seen[0][1] == {"id": 9, "kind": "club_assignment", "payload": {"club_id": 4, "club": "Juniors", "title": "Pins"}}
    left = (await db_session.execute(select(PushSubscription.endpoint))).scalars().all()
    assert sorted(left) == [f"{ENDPOINT}/1", f"{ENDPOINT}/3"]


async def test_subscriptions_are_exported_and_erased(push_on, test_user_1, db_session):
    await web_push.subscribe(db_session, test_user_1, endpoint=ENDPOINT, **KEYS)
    assert (await account.export_data(db_session, test_user_1))["push_subscriptions"][0]["service"] == "fcm.googleapis.com"
    await account.anonymise(db_session, test_user_1)
    assert (await db_session.execute(select(PushSubscription))).scalars().all() == []


def test_every_push_kind_has_a_client_template():
    source = (Path(__file__).resolve().parent.parent / "frontend" / "src" / "services" / "pushTexts.ts").read_text(
        encoding="utf-8")
    block = re.search(r"PUSH_TEXTS[^=]*= \{(.*?)\n\};", source, re.S)
    assert block is not None
    assert set(re.findall(r"^    ([a-z_]+): \{", block.group(1), re.M)) == set(web_push.PUSH_KINDS)


async def test_signing_out_everywhere_drops_the_push_subscriptions(client, push_on, token_user_1, token_user_2,
                                                                    test_user_1, db_session):
    """
    Task 39.63 (cold audit 10.12): "log out everywhere" and a password change (both auth_sessions.revoke_everywhere) used to
    leave the player's browsers subscribed, so a device signed out after a leak kept receiving the notifications.
    Another player's subscription stays.
    """
    mine = {"endpoint": ENDPOINT, "keys": KEYS}
    theirs = {"endpoint": ENDPOINT + "-other", "keys": KEYS}
    assert client.post(f"{API}/subscriptions", json=mine, headers=_auth(token_user_1)).status_code == 204
    assert client.post(f"{API}/subscriptions", json=theirs, headers=_auth(token_user_2)).status_code == 204

    assert client.post("/api/v1/auth/logout-all", headers=_auth(token_user_1)).status_code == 204
    db_session.expire_all()
    left = (await db_session.execute(select(PushSubscription.endpoint))).scalars().all()
    assert left == [theirs["endpoint"]]


async def test_a_password_reset_and_a_deletion_request_drop_the_push_subscriptions(push_on, test_user_1, db_session):
    """
    Independent review of #783: a reset by e-mail link and a deletion request revoke the tokens on their own path, not
    through revoke_everywhere; they drop the subscriptions too (web_push.forget_all), so no signed-out device - even
    during the deletion grace period - receives the player's notifications.
    """
    from src.models.user import User
    from src.services import email_links

    user_id = test_user_1.id

    async def player() -> User:
        found = await db_session.get(User, user_id, populate_existing=True)
        assert found is not None
        return found

    async def subscriptions() -> int:
        return len((await db_session.execute(select(PushSubscription.id))).scalars().all())

    await web_push.subscribe(db_session, await player(), endpoint=ENDPOINT, **KEYS)
    owner = await player()
    owner.email = "owner@example.com"
    await db_session.commit()
    token = await email_links._issue(db_session, await player(), email_links.RESET, "owner@example.com", 3600)
    await db_session.commit()
    await email_links.confirm_reset(db_session, token, "a-brand-new-secret-77")
    assert await subscriptions() == 0

    await web_push.subscribe(db_session, await player(), endpoint=ENDPOINT, **KEYS)
    await account.request_deletion(db_session, await player())
    assert await subscriptions() == 0


async def test_no_transaction_is_held_while_the_push_services_answer(push_on, test_user_1, db_session):
    """
    Task 39.64 (cold audit 10.12): the requests ran with the read transaction still open - up to MAX_SUBSCRIPTIONS x
    SEND_TIMEOUT_S with a pool connection held. Now the transaction ends before the first request.
    """
    db_session.add_all([PushSubscription(user_id=test_user_1.id, endpoint=f"{ENDPOINT}/{n}", **KEYS) for n in (1, 2)])
    await db_session.commit()
    in_transaction: list[bool] = []

    def sender(target, data):
        in_transaction.append(db_session.in_transaction())

    notification = {"id": 3, "kind": "correspondence_move", "payload": {}}
    assert await web_push.send(db_session, test_user_1.id, notification, sender=sender) == 2
    assert in_transaction == [False, False]
