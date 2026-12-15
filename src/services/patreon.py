"""
Patreon webhooks (task 25.4): the sponsor badge without a moderator for a Patreon member whose e-mail is a player's
confirmed e-mail.

Patreon (API v2, docs.patreon.com "Webhooks") POSTs member events with the headers X-Patreon-Event (the trigger) and
X-Patreon-Signature - the hex HMAC-MD5 of the raw body keyed with the webhook's secret. The body is a JSON:API member:
data.attributes.email (sent only with the campaigns.members[email] scope - a webhook made on the creator's own page has
every scope) and data.attributes.patron_status (active_patron, declined_patron, former_patron or null).

Rules:
* a body whose signature does not match the secret is refused (signature_ok);
* GRANT_EVENTS with an active patron and an e-mail: the player whose confirmed users.email equals it (users.email is
  written only after confirmation, src/services/email_links.py) gets the badge - sponsors.grant, the same as a
  moderator's grant_sponsor; a closed account gets nothing;
* other events and statuses change nothing - the badge says the player has supported the project, so a pledge ending
  does not take it away (default decision of 29.11, the owner may change it); a member with no matching player can still
  send a claim from /support for the moderators.
The member's e-mail is never logged.

The ledger and replays (task 36.12, E2): every applied delivery is a patreon_events row (src/models/patreon.py) keyed by
the SHA-256 of the trigger and the signed body (delivery_key); a delivery seen before - Patreon retrying, or a captured
request sent again - answers "duplicate" and changes nothing. The row keeps the membership facts of the event (member
id, status, amount, last charge) and the result, never the e-mail. The route also limits deliveries per address
(WEBHOOKS_PER_WINDOW per WEBHOOK_WINDOW_S).

Setting PATREON_WEBHOOK_SECRET (empty - the webhook is off and answers 404); how to make the webhook - DEPLOY.md 8f.
Route - src/api/support.py.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import constant_time
from src.core.config import settings
from src.core.types import JsonObject
from src.models.patreon import PatreonEvent
from src.models.user import User
from src.services import account_state, sponsors

logger = logging.getLogger(__name__)

EVENT_HEADER = "X-Patreon-Event"
SIGNATURE_HEADER = "X-Patreon-Signature"
# The triggers after which a member may be an active patron (a new member, a changed membership or pledge).
GRANT_EVENTS = ("members:create", "members:update", "members:pledge:create", "members:pledge:update")
ACTIVE_PATRON = "active_patron"
DUPLICATE = "duplicate"
# Deliveries per address and window (task 36.12): Patreon sends a few per membership change; far more is not Patreon.
WEBHOOKS_PER_WINDOW = 60
WEBHOOK_WINDOW_S = 60


def enabled() -> bool:
    return bool(settings.PATREON_WEBHOOK_SECRET)


def signature_ok(body: bytes, signature: str | None) -> bool:
    """Whether the signature is the hex HMAC-MD5 of the body with the webhook's secret (compared in constant time)."""
    if not signature or not enabled():
        return False
    expected = hmac.new(settings.PATREON_WEBHOOK_SECRET.encode(), body, hashlib.md5).hexdigest()
    return constant_time.same(expected, signature.strip().lower())


def active_email(event: str, payload: JsonObject) -> str | None:
    """The e-mail of an active patron in a granting event; None for anything else."""
    if event not in GRANT_EVENTS:
        return None
    data = payload.get("data")
    attributes = data.get("attributes") if isinstance(data, dict) else None
    if not isinstance(attributes, dict) or attributes.get("patron_status") != ACTIVE_PATRON:
        return None
    email = attributes.get("email")
    return email.strip().lower() if isinstance(email, str) and email.strip() else None


def _attributes(payload: JsonObject) -> JsonObject:
    data = payload.get("data")
    attributes = data.get("attributes") if isinstance(data, dict) else None
    return attributes if isinstance(attributes, dict) else {}


def _text(value: object, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def ledger_row(digest: str, event: str, payload: JsonObject, result: str, user_id: int | None) -> PatreonEvent:
    """The ledger row of a delivery: the membership facts of the event and what was done - no e-mail."""
    data = payload.get("data")
    attributes = _attributes(payload)
    amount = attributes.get("currently_entitled_amount_cents")
    return PatreonEvent(
        body_sha256=digest, event=event[:40] or "?", result=result, user_id=user_id,
        member_id=_text(data.get("id") if isinstance(data, dict) else None, 64),
        patron_status=_text(attributes.get("patron_status"), 32),
        amount_cents=amount if isinstance(amount, int) else None,
        last_charge_status=_text(attributes.get("last_charge_status"), 32),
        last_charge_date=_text(attributes.get("last_charge_date"), 40),
    )


def delivery_key(event: str, body: bytes) -> str:
    """The replay key: the SHA-256 of the trigger and the signed body (one member object may come with two triggers)."""
    return hashlib.sha256(event.encode() + b"\n" + body).hexdigest()


async def handle(db: AsyncSession, event: str, payload: JsonObject, body: bytes) -> str:
    """
    Apply one verified delivery once; returns what happened: granted, already (the player has the badge), no_player (no
    open account with this confirmed e-mail), ignored (not an active patron of a granting event) or duplicate (this very
    body was applied before). Every applied delivery is written to the ledger in the same transaction as its effect.
    """
    digest = delivery_key(event, body)
    if await db.scalar(select(PatreonEvent.id).where(PatreonEvent.body_sha256 == digest)) is not None:
        return DUPLICATE
    result, user = await _apply(db, event, payload)
    db.add(ledger_row(digest, event, payload, result, user.id if user is not None else None))
    try:
        await db.commit()
    except IntegrityError:
        # The same body arrived twice at once: the other request applied it.
        await db.rollback()
        return DUPLICATE
    if result == "granted" and user is not None:
        logger.info("Patreon %s: sponsor badge granted to user %s", event, user.id)
    return result


async def _apply(db: AsyncSession, event: str, payload: JsonObject) -> tuple[str, User | None]:
    """The effect of an event (not committed): the result and the matched player."""
    email = active_email(event, payload)
    if email is None:
        return "ignored", None
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or account_state.is_closed(user):
        logger.info("Patreon %s: an active patron without a matching open account", event)
        return "no_player", None
    return ("granted" if sponsors.grant(user) else "already"), user
