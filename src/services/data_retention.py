"""
Retention of records nobody needs any more (owner decision 15.12.2026, `docs/owner-decisions/README.md`, section 20).

What goes, and when:
- a notification the player has read, NOTIFICATION_DAYS after it was read (an unread one stays: the bell still owes it);
- a one-time link from an e-mail (email_tokens: confirmation, reset, guardian and club letters), once it has expired -
  with LINK_GRACE on top, because the guardian letters' daily allowance (email_links._guardian_letter) counts the links
  of the last day, and a link with a short lifetime must still be counted while that day runs. With the daily run a link
  goes one to two days after expiry; the privacy policy says "within two days".

What stays: direct messages (people's letters - only the account's deletion removes them, src/services/account.py) and,
for now, puzzle attempts - the solved count of achievements and the skill map are computed from all of them, so a year's
limit needs those totals kept first (ToDo, task 46.9's retention line).

A scheduled task (src/worker/tasks.py -> purge_old_records, beat_schedule in src/worker/celery_app.py) runs it once a
day. Rows go in batches of BATCH with a commit after each, so no long lock is held and an interrupted run simply goes on
the next day; a second run finds nothing left to do.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.email_token import EmailToken
from src.models.social import Notification

# How many days a read notification is kept after it was read (owner decision 15.12.2026).
NOTIFICATION_DAYS = 90
# How long an expired e-mail link is kept: the guardian letters' daily allowance looks one day back.
LINK_GRACE = timedelta(days=1)
# Rows per delete statement and commit.
BATCH = 1000


async def _purge(db: AsyncSession, model: type[Notification] | type[EmailToken], *where: ColumnElement[bool]) -> int:
    """Delete the rows matching ``where`` in batches of BATCH by id, committing each; returns how many went."""
    removed = 0
    while True:
        ids = list((await db.scalars(select(model.id).where(*where).order_by(model.id).limit(BATCH))).all())
        if not ids:
            return removed
        await db.execute(delete(model).where(model.id.in_(ids)))
        await db.commit()
        removed += len(ids)


async def purge_read_notifications(db: AsyncSession, now: datetime | None = None) -> int:
    """Read notifications older than NOTIFICATION_DAYS since reading; returns the number deleted."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=NOTIFICATION_DAYS)
    # read_at is never before created_at, so the indexed created_at narrows the scan without changing the result.
    return await _purge(
        db, Notification, Notification.created_at < cutoff, Notification.read_at.is_not(None), Notification.read_at < cutoff
    )


async def purge_expired_links(db: AsyncSession, now: datetime | None = None) -> int:
    """E-mail links expired more than LINK_GRACE ago; returns the number deleted."""
    return await _purge(db, EmailToken, EmailToken.expires_at < (now or datetime.now(UTC)) - LINK_GRACE)


async def purge_old_records(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """The daily run: every kind above, with the number of rows deleted of each (for the task's log)."""
    return {"notifications": await purge_read_notifications(db, now), "email_links": await purge_expired_links(db, now)}
