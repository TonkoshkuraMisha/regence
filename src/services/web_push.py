"""
Web Push notifications (task 24.2, owner's "do what does not need me" of 29.11.2026): system notifications on the
phone or desktop about a correspondence move, a challenge and the other events of PUSH_KINDS, even when the site is closed.

How. A player turns push on in the settings: the browser subscribes at its push service with the installation's public
key (GET /push/config) and the client stores the endpoint and keys here (POST /push/subscriptions). When a notification
of PUSH_KINDS is delivered (notifications.deliver), a Celery task (send_web_push, src/worker/tasks.py) sends it to every
subscription of the player, encrypted for the browser (pywebpush, RFC 8291) and signed with the installation's VAPID key
(RFC 8292). A subscription the push service answers 404 or 410 for is gone and is deleted. A push service out of reach
(a refused connection, a timeout - pywebpush lets the requests error through) fails only its own browser, and so does
any other error of one browser: the others still get the notification and the gone rows are still deleted (cold audit
24.12.2026, task 39.170).

Texts. The message carries no player-facing text (CLAUDE.md, invariant 1): only the notification id, kind and payload.
The service worker (frontend/public/sw.js) builds the text and the link from the templates of the player's language that
the client stored when push was turned on (services/push.ts), and shows nothing while a tab of the site is open - the
bell there already shows it.

Endpoints. The worker POSTs to whatever endpoint a subscription holds, so only the push services of the browsers are
accepted (PUSH_SERVICE_HOSTS, on the default https port, no IP literals): an arbitrary https address would let a player
make the server call into its own private network with every notification (cold audit 03.12.2026, task 39.17). The same
check runs again before sending, so a row stored before it is skipped and deleted.

Settings: WEB_PUSH_PRIVATE_KEY (empty - push is off; scripts/dev/make_vapid_keys.py makes one), WEB_PUSH_SUBJECT, the
contact the push services may use (src/core/config.py, DEPLOY.md 8g). Table push_subscriptions (src/models/push.py).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

import requests
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.errors import DomainError
from src.core.executors import run_network
from src.core.types import JsonObject
from src.db.dialect import dialect_insert
from src.db.session import end_reads
from src.models.push import PushSubscription
from src.models.user import User

logger = logging.getLogger(__name__)

# The notification kinds worth a system notification: the ones a player waits for while away from the site. Live-game
# kinds (a challenge to play now, a rematch) are left out: by the time the phone shows them the offer is usually gone.
# Every kind here has a text template on the client (services/pushTexts.ts, checked by tests/test_web_push.py).
PUSH_KINDS = ("correspondence_challenge", "correspondence_accepted", "correspondence_move", "correspondence_draw",
              "correspondence_over", "correspondence_reminder", "simul_started", "club_assignment", "club_joined",
              "post_comment", "event_invite", "event_cancelled", "event_removed")
# How many browsers one player may subscribe; a new one beyond it replaces the oldest.
MAX_SUBSCRIPTIONS = 10
# How long a push service keeps an undelivered message (seconds): a correspondence move is still news a day later.
TTL_S = 24 * 60 * 60
# The push service's answers meaning "this subscription no longer exists".
GONE_STATUSES = (404, 410)
# A request to a push service must not hold the worker for long.
SEND_TIMEOUT_S = 10.0
ENDPOINT_MAX = 1000
KEY_MAX = 200
# The push services of the browsers (the host of a subscription's endpoint is one of these or a subdomain of one):
# Chrome, Edge, Opera and Samsung Internet use Firebase Cloud Messaging, Firefox uses Mozilla's autopush, Safari uses
# Apple's, and older Edge the Windows notification service. A new browser's service is one more entry here.
PUSH_SERVICE_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "push.services.mozilla.com", "push.apple.com",
                      "notify.windows.com")


@lru_cache(maxsize=4)
def _public_key_of(private_key: str) -> str:
    vapid = Vapid02.from_string(private_key)
    raw = vapid.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def public_key() -> str | None:
    """The installation's VAPID public key (base64url) for the browser's subscribe call; None while push is off."""
    return _public_key_of(settings.WEB_PUSH_PRIVATE_KEY) if settings.WEB_PUSH_PRIVATE_KEY else None


def wanted(notification: JsonObject) -> bool:
    """Whether a delivered notification goes out as a push: push is on and the kind is one of PUSH_KINDS."""
    return bool(settings.WEB_PUSH_PRIVATE_KEY) and notification.get("kind") in PUSH_KINDS


def endpoint_allowed(endpoint: str) -> bool:
    """
    Whether the endpoint belongs to a browser push service: https on the default port, no credentials, a host name (not
    an IP literal) that is one of PUSH_SERVICE_HOSTS or a subdomain of one.
    """
    if len(endpoint) > ENDPOINT_MAX:
        return False
    try:
        url = urlparse(endpoint)
        port = url.port
    except ValueError:  # a malformed port or bracketed host
        return False
    host = (url.hostname or "").lower().rstrip(".")
    if url.scheme != "https" or port not in (None, 443) or url.username is not None or url.password is not None:
        return False
    return any(host == known or host.endswith("." + known) for known in PUSH_SERVICE_HOSTS)


def _check(endpoint: str, p256dh: str, auth: str) -> None:
    if not endpoint_allowed(endpoint) or not 1 <= len(p256dh) <= KEY_MAX or not 1 <= len(auth) <= KEY_MAX:
        raise DomainError("push_subscription_invalid")


async def subscribe(db: AsyncSession, user: User, *, endpoint: str, p256dh: str, auth: str) -> None:
    """
    Store (or move to this player) a browser's subscription; beyond MAX_SUBSCRIPTIONS the oldest one goes. Safe to call
    twice at once: one upsert on the endpoint, the player's row locked while the subscriptions are counted.
    """
    if not settings.WEB_PUSH_PRIVATE_KEY:
        raise DomainError("push_off")
    _check(endpoint, p256dh, auth)
    # The player's row is locked until the commit (task 39.65): two new browsers at once each counted only its own row,
    # and the player kept MAX_SUBSCRIPTIONS + 1. FOR NO KEY UPDATE does not block the foreign-key checks of other tables.
    await db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    # One upsert on the unique endpoint (task 39.65): "look it up, then add" made a double click - or one browser
    # signing in as two players at once - a 500 on push_subscriptions_endpoint_key.
    insert = dialect_insert(db, PushSubscription).values(user_id=user.id, endpoint=endpoint, p256dh=p256dh, auth=auth)
    await db.execute(insert.on_conflict_do_update(
        index_elements=["endpoint"],
        set_={"user_id": insert.excluded.user_id, "p256dh": insert.excluded.p256dh, "auth": insert.excluded.auth}))
    ids = await _newest_first(db, user.id)
    if len(ids) > MAX_SUBSCRIPTIONS:
        await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(ids[MAX_SUBSCRIPTIONS:])))
    await db.commit()


async def forget_all(db: AsyncSession, user_id: int) -> None:
    """
    Delete every subscription of the player, without a commit: the caller commits it together with the token revocation
    (task 39.63) - "log out everywhere", a password change or reset, two-step sign-in, a deletion request. A device
    signed out that way must receive no more of the player's notifications.
    """
    await db.execute(delete(PushSubscription).where(PushSubscription.user_id == user_id))


async def _newest_first(db: AsyncSession, user_id: int) -> list[int]:
    """The ids of the player's subscriptions, the newest first."""
    return list((await db.execute(select(PushSubscription.id).where(PushSubscription.user_id == user_id)
                                  .order_by(PushSubscription.id.desc()))).scalars().all())


async def unsubscribe(db: AsyncSession, user: User, endpoint: str) -> None:
    """Forget the player's subscription of this browser (turning push off in the settings)."""
    await db.execute(delete(PushSubscription).where(PushSubscription.user_id == user.id,
                                                    PushSubscription.endpoint == endpoint))
    await db.commit()


def message(notification: JsonObject) -> str:
    """The push message: the notification without any text - id, kind and payload (the service worker builds the text)."""
    return json.dumps({"id": notification.get("id"), "kind": notification.get("kind"),
                       "payload": notification.get("payload") or {}}, ensure_ascii=False)


@dataclass(frozen=True)
class Target:
    """One subscription as plain values, read before the sending starts: no database object outlives its transaction."""
    id: int
    endpoint: str
    p256dh: str
    auth: str


def _send(target: Target, data: str) -> None:
    webpush(subscription_info={"endpoint": target.endpoint, "keys": {"p256dh": target.p256dh, "auth": target.auth}},
            data=data, vapid_private_key=settings.WEB_PUSH_PRIVATE_KEY,
            vapid_claims={"sub": settings.WEB_PUSH_SUBJECT}, ttl=TTL_S, timeout=SEND_TIMEOUT_S)


def _status(exc: WebPushException) -> int | None:
    response: Any = getattr(exc, "response", None)
    return getattr(response, "status_code", None)


async def _deliver(target: Target, data: str, user_id: int, sender: Callable[[Target, str], None]) -> str:
    """
    One browser: "sent", "gone" (the push service forgot it, or its endpoint is not a push service) or "failed" (an
    error status, or a push service out of reach).
    """
    if not endpoint_allowed(target.endpoint):  # stored before the push-service check (task 39.17)
        return "gone"
    try:
        await run_network(sender, target, data)   # the network pool (task 43.9)
        return "sent"
    except WebPushException as exc:
        if _status(exc) in GONE_STATUSES:
            return "gone"
        logger.warning("Web push to user %s failed: %s", user_id, exc)
        return "failed"
    except requests.RequestException as exc:   # pywebpush posts with requests and lets its errors through
        logger.warning("Web push to user %s could not reach the push service: %s", user_id, exc)
        return "failed"


async def send(db: AsyncSession, user_id: int, notification: JsonObject,
               sender: Callable[[Target, str], None] = _send) -> int:
    """
    Send the notification to every subscription of the player; returns how many push services accepted it. Gone
    subscriptions and ones whose endpoint is not a push service (endpoint_allowed) are deleted, other failures are
    logged. The subscriptions are read first and the transaction ends before any request (cold audit 10.12, task 39.64:
    up to MAX_SUBSCRIPTIONS x SEND_TIMEOUT_S with a database connection held); the requests run side by side in threads
    (pywebpush blocks), and the gone rows are deleted in a short transaction of their own. An error of one browser that
    _deliver does not expect counts as a failure of that browser and is logged with its traceback, so it neither stops
    the others nor keeps the gone rows (task 39.170).
    """
    if not wanted(notification):
        return 0
    rows = (await db.execute(select(PushSubscription).where(PushSubscription.user_id == user_id))).scalars().all()
    targets = [Target(row.id, row.endpoint, row.p256dh, row.auth) for row in rows]
    await end_reads(db)
    data = message(notification)
    results = await asyncio.gather(*(_deliver(target, data, user_id, sender) for target in targets),
                                   return_exceptions=True)
    outcomes: list[str] = []
    for result in results:
        if isinstance(result, BaseException):
            logger.error("Web push to user %s failed unexpectedly", user_id, exc_info=result)
            outcomes.append("failed")
        else:
            outcomes.append(result)
    gone = [target.id for target, outcome in zip(targets, outcomes, strict=True) if outcome == "gone"]
    if gone:
        await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
        await db.commit()
    return outcomes.count("sent")


async def export(db: AsyncSession, user: User) -> list[JsonObject]:
    """The account export part: which push services hold a subscription of the player and since when (no keys)."""
    rows = (await db.execute(select(PushSubscription).where(PushSubscription.user_id == user.id)
                             .order_by(PushSubscription.id))).scalars().all()
    return [{"service": urlparse(row.endpoint).netloc,
             "created_at": row.created_at.isoformat() if row.created_at else None} for row in rows]
