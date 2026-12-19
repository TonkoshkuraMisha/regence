"""
Supporting the project and the sponsor badge (task 25.4, owner decision 28.11.2026: no paid plans; voluntary donations
and a badge next to the sponsor's name and photo, without any advantage in play).

* The ways to support are the setting SUPPORT_METHODS (src/core/config.py, .env): platform links (Patreon, Ko-fi, Buy Me a
  Coffee, any link) and crypto wallet addresses. methods() checks them: an item of an unknown kind, a link that is not
  https or a wallet without a network and an address is left out with a warning in the log. The client builds the
  labels itself from the kind (the catalogue); the server sends no interface text.
* A donation is tied to an account by a claim: the player names the way they gave and a reference (the transaction id,
  the platform name), and the claim goes to the moderators' queue (reports, kind sponsor_claim; one open per player). The
  moderator checks it and decides grant_sponsor (src/services/moderation.py): users.sponsor_since is set, and from then
  the badge is shown wherever the player's name and avatar are (badge()). A Patreon webhook grants it the same way to an
  active patron whose e-mail is the player's confirmed e-mail (src/services/patreon.py); both go through grant().
* Personal data: the claims and sponsor_since are in the account export and are erased with the account
  (src/services/account.py).

Routes - src/api/support.py.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.dialect import xact_lock
from src.models.moderation import REQUEST_LOCK_NAMESPACE, Report
from src.models.user import User

logger = logging.getLogger(__name__)

# Kinds of ways to support: platforms with a page link, any other link, a crypto wallet. A new kind is a value here
# and a label in the client catalogues (support.kinds.*).
LINK_KINDS = ("patreon", "kofi", "buymeacoffee", "link")
CRYPTO_KIND = "crypto"
# The longest reference a claim keeps (a transaction id is up to 66 characters, a platform name is short).
REFERENCE_MAX = 200
CLAIM_KIND = "sponsor_claim"


def methods() -> list[JsonObject]:
    """
    The checked ways to support, each with its key (the one a claim names): the kind for a link, "crypto:<network>" for
    a wallet. Duplicate keys keep the first item.
    """
    result: list[JsonObject] = []
    seen: set[str] = set()
    for raw in settings.SUPPORT_METHODS:
        kind = str(raw.get("kind", "")).strip().lower()
        if kind in LINK_KINDS and str(raw.get("url", "")).startswith("https://"):
            item = {"key": kind, "kind": kind, "url": raw["url"]}
        elif kind == CRYPTO_KIND and raw.get("network") and raw.get("address"):
            network = str(raw["network"]).strip().upper()
            item = {"key": f"crypto:{network}", "kind": kind, "network": network, "address": str(raw["address"]).strip()}
        else:
            logger.warning("SUPPORT_METHODS item is skipped: %s", raw)
            continue
        if item["key"] not in seen:
            seen.add(item["key"])
            result.append(item)
    return result


def grant(user: User, now: datetime | None = None) -> bool:
    """Give the badge (the caller commits); False - the player already has it, and the first date is kept."""
    if user.sponsor_since is not None:
        return False
    user.sponsor_since = now or datetime.now(UTC)
    return True


def badge(user: User | None) -> bool:
    """Whether to show the sponsor badge next to the player."""
    return user is not None and user.sponsor_since is not None



async def claim(db: AsyncSession, user: User, method: str, reference: str) -> Report:
    """
    "I have supported the project": a claim for the moderators with the way (a key of methods()) and the reference.
    One open claim per player: the player's request lock (REQUEST_LOCK_NAMESPACE, task 39.98) orders a double click,
    so the second call sees the first claim.
    """
    reference = " ".join(reference.split())[:REFERENCE_MAX]
    if method not in {item["key"] for item in methods()} or not reference:
        raise DomainError("sponsor_claim_invalid")
    await xact_lock(db, REQUEST_LOCK_NAMESPACE, user.id)
    exists = await db.scalar(select(Report.id).where(
        Report.reporter_id == user.id, Report.kind == CLAIM_KIND, Report.status == "open"))
    if exists is not None:
        raise DomainError("report_duplicate")
    item = Report(kind=CLAIM_KIND, reporter_id=user.id, target_id=user.id, reason="other", subject=method,
                  comment=reference)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def my_claims(db: AsyncSession, user: User) -> list[JsonObject]:
    """The player's own claims, newest first (for the support page and the account export)."""
    rows = (await db.execute(select(Report).where(Report.reporter_id == user.id, Report.kind == CLAIM_KIND)
                             .order_by(Report.id.desc()))).scalars().all()
    return [{"id": r.id, "method": r.subject, "reference": r.comment, "status": r.status, "action": r.action,
             "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]
