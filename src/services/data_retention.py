"""
Retention of records nobody needs any more (owner decision 15.12.2026, `docs/owner-decisions/README.md`, section 20).

What goes, and when:
- a notification the player has read, NOTIFICATION_DAYS after it was read (an unread one stays: the bell still owes it);
- a one-time link from an e-mail (email_tokens: confirmation, reset, guardian and club letters), once it has expired -
  with LINK_GRACE on top, because the guardian letters' daily allowance (email_links._guardian_letter) counts the links
  of the last day, and a link with a short lifetime must still be counted while that day runs. With the daily run a link
  goes one to two days after expiry; the privacy policy says "within two days".

- a puzzle attempt, ATTEMPT_DAYS after it was made - folded first into puzzle_attempt_totals (counts by theme, the
  solved count, the clean tail of the streak), so the skill map, the achievements and the streak keep their numbers.
  The attempts are taken by DELETE ... RETURNING and folded in the same transaction: a row is counted by the run that
  deleted it and by no other, so two runs at once cannot fold one attempt twice.

What stays: direct messages (people's letters - only the account's deletion removes them, src/services/account.py).

A scheduled task (src/worker/tasks.py -> purge_old_records, beat_schedule in src/worker/celery_app.py) runs it once a
day. Rows go in batches of BATCH with a commit after each, so no long lock is held and an interrupted run simply goes on
the next day; a second run finds nothing left to do.
"""

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, case, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.dialect import dialect_insert
from src.models.email_token import EmailToken
from src.models.puzzle import ALL_THEMES, PuzzleAttempt, PuzzleAttemptTotal, PuzzleTheme
from src.models.social import Notification

# How many days a read notification is kept after it was read (owner decision 15.12.2026).
NOTIFICATION_DAYS = 90
# How long an expired e-mail link is kept: the guardian letters' daily allowance looks one day back.
LINK_GRACE = timedelta(days=1)
# How many days a puzzle attempt is kept before it is folded into the totals (owner decision 15.12.2026: a year).
ATTEMPT_DAYS = 365
# Rows per delete statement and commit.
BATCH = 1000
# Total rows per upsert statement: a batch of BATCH attempts across many players and themes makes up to BATCH x (themes
# + 1) rows of five values, past asyncpg's 32767 bind parameters (review of #1163); 2000 rows are 10000 parameters.
UPSERT_ROWS = 2000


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


def _fold(rows: list[tuple[int, int, bool, int]], themes: dict[int, list[str]]) -> dict[tuple[int, str], list[int]]:
    """
    The totals of deleted attempts (user_id, puzzle_id, solved, hints_used), oldest first: [attempts, solved, clean_tail]
    per (player, theme); clean_tail - the clean solves at the newest end, on the ALL_THEMES row only. A pure rule.
    """
    totals: dict[tuple[int, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for user_id, puzzle_id, solved, hints in rows:
        everything = totals[(user_id, ALL_THEMES)]
        everything[2] = everything[2] + 1 if solved and not hints else 0
        for theme in (ALL_THEMES, *themes.get(puzzle_id, ())):
            total = totals[(user_id, theme)]
            total[0] += 1
            total[1] += int(solved)
    return totals


async def _add_totals(db: AsyncSession, rows: list[dict[str, int | str]]) -> None:
    """
    Add counts to puzzle_attempt_totals (one upsert). The batch's clean tail continues the stored one only when the whole
    batch of that player was clean (its tail equals its attempts); a theme row's tail is always 0 and stays 0.
    """
    upsert = dialect_insert(db, PuzzleAttemptTotal).values(rows)
    new = upsert.excluded
    await db.execute(upsert.on_conflict_do_update(index_elements=["user_id", "theme"], set_={
        "attempts": PuzzleAttemptTotal.attempts + new.attempts,
        "solved": PuzzleAttemptTotal.solved + new.solved,
        "clean_tail": case((new.clean_tail == new.attempts, PuzzleAttemptTotal.clean_tail + new.clean_tail),
                           else_=new.clean_tail),
    }))


async def fold_old_attempts(db: AsyncSession, now: datetime | None = None) -> int:
    """Puzzle attempts older than ATTEMPT_DAYS: folded into puzzle_attempt_totals and deleted; returns how many went."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=ATTEMPT_DAYS)
    folded = 0
    while True:
        # Oldest first, in the order the streak reads them (created_at, then id): the clean tail is the newest run.
        ids = list((await db.scalars(select(PuzzleAttempt.id).where(PuzzleAttempt.created_at < cutoff)
                                     .order_by(PuzzleAttempt.created_at, PuzzleAttempt.id).limit(BATCH))).all())
        if not ids:
            return folded
        # Only the rows this statement deleted come back: a concurrent run that took them first leaves nothing here.
        gone = sorted((await db.execute(
            delete(PuzzleAttempt).where(PuzzleAttempt.id.in_(ids)).returning(
                PuzzleAttempt.created_at, PuzzleAttempt.id, PuzzleAttempt.user_id, PuzzleAttempt.puzzle_id,
                PuzzleAttempt.solved, PuzzleAttempt.hints_used))).all())
        if gone:
            themes: dict[int, list[str]] = defaultdict(list)
            for puzzle_id, theme in await db.execute(select(PuzzleTheme.puzzle_id, PuzzleTheme.theme).where(
                    PuzzleTheme.puzzle_id.in_({row.puzzle_id for row in gone}))):
                themes[puzzle_id].append(theme)
            totals = _fold([(row.user_id, row.puzzle_id, row.solved, row.hints_used) for row in gone], themes)
            # In key order: two runs folding into the same rows lock them in one order (no deadlock).
            rows: list[dict[str, int | str]] = [
                {"user_id": user_id, "theme": theme, "attempts": a, "solved": s, "clean_tail": tail}
                for (user_id, theme), (a, s, tail) in sorted(totals.items())]
            for start in range(0, len(rows), UPSERT_ROWS):
                await _add_totals(db, rows[start:start + UPSERT_ROWS])
        await db.commit()
        folded += len(gone)


async def purge_old_records(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """The daily run: every kind above, with the number of rows deleted of each (for the task's log)."""
    return {"notifications": await purge_read_notifications(db, now), "email_links": await purge_expired_links(db, now),
            "puzzle_attempts": await fold_old_attempts(db, now)}
