# --- FILE: src/services/notifications.py ---
"""
Notification centre (task 17.1): recording a notification and delivering it to the player's open tabs over WebSocket (event
"notification"). Delivery is best-effort: the notification is already in the database,
and the bell will show it on the next request.

Data: the notifications table (src/models/social.py): kind, payload (parameters for the text - the client assembles the
text itself from the catalogue), read time. Routes - src/api/social.py.

A payload names another player only under the keys of NAME_KEYS; when that player's account is anonymised, those keys
are rewritten to the anonymous name (src/services/account_names.py, task 51.2).

Delivery also queues a Web Push for the kinds of src/services/web_push.PUSH_KINDS when push is set up (the Celery task
send_web_push sends it to the player's subscribed browsers).

A scheduled notice (the warm-up reminder, the legends week) is claimed once per player and period with a Redis marker
``notified:<kind>:<period>:<user id>`` (``claim_once``, task 39.72), so overlapping runs of the job never send it twice.

Order in WebSocket handlers and background tasks: ``record`` -> release the database session -> ``deliver`` (the network
must not hold a database connection). ``push`` does both steps in a row and is suitable only for HTTP handlers.
The last filter (task 46.9): a notification of CONTACT_KINDS - one player reaching another - names its actor, and
``record`` drops it (returns None, records nothing) when a block stands between the two or, for an invitation, the
rules of contact_rules.may_invite refuse it (kid mode). Every channel checks this before; the filter catches a channel
that forgot. Notifications of a game already running (a move, a draw offer, a deadline) are never dropped: a block must
not make a player lose on time. ``deliver`` and ``push`` take the dropped None in stride.
"""

import logging
from datetime import UTC, datetime
from typing import overload

from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.models.social import Notification
from src.models.user import User
from src.services import contact_rules

logger = logging.getLogger(__name__)

# Notification kinds: a game challenge, a rematch offer, a tournament round played, a moderator's answer to a report,
# a warm-up reminder, a comment on a post, an arena start reminder, the start of the legends week, correspondence
# games (task 17.2: a challenge, an accepted challenge, the opponent's move, a draw offer, the end; task 35.19: a
# reminder of the running deadline), the start of a simul the player joined, coaching clubs (task 25.3: a student
# joined - to the coach, a new homework - to the students), a moderator's decision against the player with its reason
# (moderation_action, DSA) and the fair-play flag set or removed, with the reason (fair_play_flag, task 36.5), custom
# tournaments (sprint 47: an invitation, a tournament the organiser cancelled - to its players, a player the organiser
# removed - to that player, with the reason code), and the rating an opponent found cheating took and that came back
# (rating_returned, task 46.6). A new
# kind is added here and to the client catalogues; an unknown kind is a programmer error (assert in ``record``). A kind by
# which one player reaches another also goes into CONTACT_KINDS (record then requires its actor_id).
KINDS = ("challenge", "rematch", "tournament_round", "report_answer", "workout_reminder", "post_comment",
         "arena_reminder", "arena_podium", "legends_week", "correspondence_challenge", "correspondence_accepted",
         "correspondence_move", "correspondence_draw", "correspondence_over", "correspondence_reminder", "simul_started",
         "club_joined", "club_assignment", "moderation_action", "fair_play_flag", "event_invite", "event_cancelled",
         "event_removed", "rating_returned")
# The payload keys that hold another player's username, per kind (task 51.2, GDPR): when that player's account is
# anonymised, account_names.scrub rewrites these keys in everyone's notifications to the anonymous name. A guard test
# (tests/test_account_name_scrub.py) fails when the code fills a payload key from a username that is not listed here.
NAME_KEYS: dict[str, tuple[str, ...]] = {
    "challenge": ("from",), "rematch": ("from",), "post_comment": ("from",), "correspondence_challenge": ("from",),
    "correspondence_accepted": ("opponent",), "correspondence_move": ("opponent",),
    "correspondence_draw": ("opponent",), "correspondence_reminder": ("opponent",),
    "club_joined": ("username",), "simul_started": ("host",),
    # The addressee's own name: the link to their rating chart (task 46.6).
    "rating_returned": ("username",),
}
# The kinds by which one player reaches another (an actor is named): a block closes them, so record drops them when one
# stands between the actor and the addressee. The personal invitations among them also follow kid mode (may_invite).
CONTACT_KINDS = frozenset(("challenge", "rematch", "correspondence_challenge", "post_comment", "club_joined",
                           "simul_started", "event_invite"))
INVITATION_KINDS = frozenset(("challenge", "correspondence_challenge"))

# How many of the latest notifications are given to the client. Old rows are not deleted here: a read one goes 90 days
# after reading (src/services/data_retention.py), an unread one stays until it is read.
KEEP = 50


def view(n: Notification) -> JsonObject:
    """A notification in the form the client receives (both in the API response and in the WebSocket event)."""
    created = n.created_at.isoformat() if n.created_at else None
    return {"id": n.id, "kind": n.kind, "payload": n.payload or {}, "created_at": created, "read": n.read_at is not None}


async def _closed(db: AsyncSession, actor_id: int, user_id: int, kind: str) -> bool:
    """Whether the contact rules close this notification from actor to the addressee (the module's last filter)."""
    if kind in INVITATION_KINDS:
        actor, addressee = await db.get(User, actor_id), await db.get(User, user_id)
        return actor is None or addressee is None or not await contact_rules.may_invite(db, actor, addressee)
    return await contact_rules.blocked_either_way(db, actor_id, user_id)


@overload
async def record(db: AsyncSession, user_id: int, kind: str, payload: JsonObject, *, commit: bool = True,
                 actor_id: None = None) -> JsonObject: ...


@overload
async def record(db: AsyncSession, user_id: int, kind: str, payload: JsonObject, *, commit: bool = True,
                 actor_id: int) -> JsonObject | None: ...


async def record(db: AsyncSession, user_id: int, kind: str, payload: JsonObject, *, commit: bool = True,
                 actor_id: int | None = None) -> JsonObject | None:
    """
    Records a notification (without delivery); returns its form for the client. commit=False - the record stays in the
    caller's transaction (the caller commits together with its own changes). A kind of CONTACT_KINDS needs its actor_id
    (and only it takes one); such a notification the contact rules close is not recorded - None (the module docstring).
    """
    assert kind in KINDS, kind
    assert (kind in CONTACT_KINDS) == (actor_id is not None), kind
    if actor_id is not None and await _closed(db, actor_id, user_id, kind):
        logger.debug("Notification %s from user %s to user %s dropped by the contact rules", kind, actor_id, user_id)
        return None
    notification = Notification(user_id=user_id, kind=kind, payload=payload)
    db.add(notification)
    await db.flush()
    if commit:
        await db.commit()
        await db.refresh(notification)
    return view(notification)


async def deliver(user_id: int, notification: JsonObject | None) -> None:
    """
    Sending to open tabs - after the record and after releasing the database session (the WebSocket rule). None - a
    notification record dropped (the last filter): nothing to send.
    """
    if notification is None:
        return
    try:
        from src.services.connection_manager import manager

        await manager.send_personal_message({"event": "notification", "notification": notification}, user_id)
    except Exception as exc:  # the notification is already recorded - a delivery failure is not critical
        logger.warning("Notification delivery failed for user %s: %s", user_id, exc)
    # A system notification for the player's subscribed browsers (task 24.2): queued, the worker sends it.
    from src.services import task_dispatch, web_push

    if web_push.wanted(notification):
        await task_dispatch.schedule_web_push(user_id, notification)


async def push(db: AsyncSession, user_id: int, kind: str, payload: JsonObject, *,
               actor_id: int | None = None) -> JsonObject | None:
    """Record (with commit) and deliver at once; the database session is not released meanwhile - see the module docstring."""
    notification = await record(db, user_id, kind, payload, actor_id=actor_id)
    await deliver(user_id, notification)
    return notification


async def retract(db: AsyncSession, user_ids: list[int], kind: str, code: str) -> int:
    """
    Removes the invitation notification ``kind`` that carries ``code`` from these players' lists (48.6: a withdrawn
    challenge must not stay in the bell with a link that answers "invalid or expired"). Scoped by user_id, so it walks
    only those players' rows; a Web Push already shown on a device is not recalled. Returns the number removed.
    """
    if not user_ids:
        return 0
    result = await db.execute(delete(Notification).where(
        Notification.user_id.in_(user_ids), Notification.kind == kind,
        Notification.payload["code"].as_string() == code))
    await db.commit()
    return int(getattr(result, "rowcount", 0) or 0)


async def latest(db: AsyncSession, user_id: int) -> JsonObject:
    """The player's last KEEP notifications (newest first) and the number of unread (all of them, not only shown)."""
    rows = (await db.execute(
        select(Notification).where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc(), Notification.id.desc()).limit(KEEP)
    )).scalars().all()
    unread = await db.scalar(unread_count(user_id)) or 0
    return {"unread": unread, "items": [view(n) for n in rows]}


def unread_count(user_id: int) -> Select[tuple[int]]:
    """The query of a player's unread notifications count; served by the partial index ix_notifications_unread."""
    return select(func.count()).select_from(Notification).where(Notification.user_id == user_id,
                                                                 Notification.read_at.is_(None))


async def mark_read(db: AsyncSession, user_id: int, ids: list[int] | None) -> None:
    """Marks the player's notifications with the numbers ids as read; without ids (None or an empty list) - all unread."""
    query = update(Notification).where(Notification.user_id == user_id, Notification.read_at.is_(None))
    if ids:
        query = query.where(Notification.id.in_(ids))
    await db.execute(query.values(read_at=datetime.now(UTC)))
    await db.commit()


# A scheduled notice claimed for one player and one period (task 39.72) lives this long in Redis: past the longest
# period that uses it (a week), so the claim outlasts every run of the same period.
ONCE_MARKER_TTL_S = 8 * 24 * 3600


async def claim_once(kind: str, period: str, user_id: int) -> bool:
    """
    Whether this run may send the scheduled notice ``kind`` of ``period`` (a day, a week) to the player: an atomic SET NX
    of a Redis marker, so two runs of the same job (two beat processes during a deploy) never both send it. The jobs
    still skip the players their database read shows as notified; this closes the gap between that read and the write.
    A claimed notice that then fails to send is not retried in the period - one reminder too few, never one too many.
    """
    from src.db import redis as redis_module

    return bool(await redis_module.redis_client.set(f"notified:{kind}:{period}:{int(user_id)}", "1", nx=True,
                                                    ex=ONCE_MARKER_TTL_S))
