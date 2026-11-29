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

Setting PATREON_WEBHOOK_SECRET (empty - the webhook is off and answers 404); how to make the webhook - DEPLOY.md 8f.
Route - src/api/support.py.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.models.user import User
from src.services import account_state, sponsors

logger = logging.getLogger(__name__)

EVENT_HEADER = "X-Patreon-Event"
SIGNATURE_HEADER = "X-Patreon-Signature"
# The triggers after which a member may be an active patron (a new member, a changed membership or pledge).
GRANT_EVENTS = ("members:create", "members:update", "members:pledge:create", "members:pledge:update")
ACTIVE_PATRON = "active_patron"


def enabled() -> bool:
    return bool(settings.PATREON_WEBHOOK_SECRET)


def signature_ok(body: bytes, signature: str | None) -> bool:
    """Whether the signature is the hex HMAC-MD5 of the body with the webhook's secret (compared in constant time)."""
    if not signature or not enabled():
        return False
    expected = hmac.new(settings.PATREON_WEBHOOK_SECRET.encode(), body, hashlib.md5).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


def active_email(event: str, payload: dict) -> str | None:
    """The e-mail of an active patron in a granting event; None for anything else."""
    if event not in GRANT_EVENTS:
        return None
    data = payload.get("data")
    attributes = data.get("attributes") if isinstance(data, dict) else None
    if not isinstance(attributes, dict) or attributes.get("patron_status") != ACTIVE_PATRON:
        return None
    email = attributes.get("email")
    return email.strip().lower() if isinstance(email, str) and email.strip() else None


async def handle(db: AsyncSession, event: str, payload: dict) -> str:
    """
    Apply one verified event; returns what happened: granted, already (the player has the badge), no_player (no open
    account with this confirmed e-mail) or ignored (not an active patron of a granting event).
    """
    email = active_email(event, payload)
    if email is None:
        return "ignored"
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or account_state.is_closed(user):
        logger.info("Patreon %s: an active patron without a matching open account", event)
        return "no_player"
    if not sponsors.grant(user):
        return "already"
    await db.commit()
    logger.info("Patreon %s: sponsor badge granted to user %s", event, user.id)
    return "granted"
