"""
Mail suppression (task 41.1): addresses that get no more letters, from the provider's delivery events.

Brevo's transactional webhook (src/api/mail.py) POSTs one event per delivery problem - or a list of them when batching
is on - as JSON with at least "event" and "email". The events that mean "never send again" are SUPPRESSING_EVENTS:
a hard bounce, an invalid or blocked address, a spam complaint. A soft bounce (a full mailbox, a server down) is
temporary and the provider already retries it, so it changes nothing; "unsubscribed" is Brevo's own list and Brevo
itself stops mail to it. Everything else (delivered, opened, clicked) is ignored.

The address is stored only as the SHA-256 of its trimmed lower-case form (address_key): the table must answer "is this
address suppressed?" and never needs to list addresses. Recording is idempotent (a provider retry or a second event for
the same address keeps the first row). mailer.send asks is_suppressed before queueing a letter; account deletion calls
forget for the account's address - the account's data goes, even as a hash, at the cost that a new account on the same
address may bounce once more before Brevo reports it again. Changing or unbinding an address without deleting the
account keeps the row on purpose: the address itself is still bad, and the hash cannot be turned back into it.
Table - src/models/mail_suppression.py; setting - BREVO_WEBHOOK_TOKEN (DEPLOY.md 8a).
"""

import hashlib
import hmac
import logging

from sqlalchemy import delete, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.types import JsonObject
from src.models.mail_suppression import SUPPRESSION_REASONS, MailSuppression

logger = logging.getLogger(__name__)

# Brevo event name -> the stored reason (src/models/mail_suppression.SUPPRESSION_REASONS).
SUPPRESSING_EVENTS: dict[str, str] = {
    "hard_bounce": "hard_bounce",
    "invalid_email": "invalid_email",
    "blocked": "blocked",
    "spam": "spam",
    "complaint": "spam",
}
assert set(SUPPRESSING_EVENTS.values()) <= set(SUPPRESSION_REASONS)
# Deliveries per client IP and window: a burst of bounces after a send is a few dozen; far more is not Brevo.
WEBHOOKS_PER_WINDOW = 120
WEBHOOK_WINDOW_S = 60
# The most events one request may carry (Brevo's batch webhooks send at most a few hundred).
MAX_EVENTS_PER_REQUEST = 1000


def enabled() -> bool:
    """The webhook is on only with its token set (an empty token - the route answers 404)."""
    return bool(settings.BREVO_WEBHOOK_TOKEN)


def token_ok(authorization: str | None) -> bool:
    """Whether the request carries "Bearer <BREVO_WEBHOOK_TOKEN>" (compared in constant time)."""
    if not authorization or not enabled():
        return False
    scheme, _, token = authorization.partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(token.strip(), settings.BREVO_WEBHOOK_TOKEN)


def address_key(email: str) -> str:
    """The stored form of an address: the hex SHA-256 of it trimmed and lower-cased."""
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def suppression_of(event: JsonObject) -> tuple[str, str] | None:
    """(address, reason) when the event means "do not send again"; None for every other event or a malformed one."""
    reason = SUPPRESSING_EVENTS.get(str(event.get("event", "")))
    email = event.get("email")
    if reason is None or not isinstance(email, str) or "@" not in email:
        return None
    return email, reason


def _insert(db: AsyncSession) -> postgresql.Insert | sqlite.Insert:
    """INSERT that keeps an existing row (ON CONFLICT DO NOTHING) for the session's dialect."""
    if db.bind.dialect.name == "postgresql":
        return postgresql.insert(MailSuppression)
    return sqlite.insert(MailSuppression)


async def record(db: AsyncSession, events: list[JsonObject]) -> int:
    """Stores the suppressing events among events (idempotent per address); the number of suppressing events seen."""
    seen = 0
    for event in events:
        found = suppression_of(event)
        if found is None:
            continue
        email, reason = found
        seen += 1
        await db.execute(_insert(db).values(address_sha256=address_key(email), reason=reason)
                         .on_conflict_do_nothing(index_elements=["address_sha256"]))
        logger.info("mail_suppressed", extra={"reason": reason})  # the address is never logged
    await db.commit()
    return seen


async def is_suppressed(db: AsyncSession, email: str) -> bool:
    """Whether letters to this address must not be sent."""
    found = await db.scalar(select(MailSuppression.address_sha256)
                            .where(MailSuppression.address_sha256 == address_key(email)))
    return found is not None


async def forget(db: AsyncSession, email: str) -> None:
    """Removes the address's row (account deletion); the caller commits."""
    await db.execute(delete(MailSuppression).where(MailSuppression.address_sha256 == address_key(email)))
