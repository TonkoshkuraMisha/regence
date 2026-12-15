"""
Retention (owner decision 15.12.2026, src/services/data_retention.py): read notifications go NOTIFICATION_DAYS after
reading, unread ones stay; e-mail links go LINK_GRACE after expiry, live ones stay. Time is the test's input: each rule is
checked a moment before and a moment after its line. Rows go in batches, and a second run finds nothing.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from src.models.email_token import EmailToken
from src.models.social import Notification
from src.services import data_retention, email_links

NOW = datetime(2027, 6, 1, 12, 0, tzinfo=UTC)
DAY = timedelta(days=1)


async def _count(db, model) -> int:
    return await db.scalar(select(func.count()).select_from(model)) or 0


async def test_read_notifications_go_after_ninety_days_unread_ones_stay(db_session, test_user_1):
    line = NOW - timedelta(days=data_retention.NOTIFICATION_DAYS)
    rows = {
        "read just past the line": (line - timedelta(minutes=1), line - timedelta(minutes=1)),
        "read just inside the line": (line - DAY, line + timedelta(minutes=1)),
        "old but never read": (line - 30 * DAY, None),
    }
    for kind, (created, read) in rows.items():
        db_session.add(
            Notification(user_id=test_user_1.id, kind="challenge", payload={"note": kind}, created_at=created, read_at=read)
        )
    await db_session.commit()
    assert await data_retention.purge_read_notifications(db_session, NOW) == 1
    left = {n.payload["note"] for n in (await db_session.scalars(select(Notification))).all()}
    assert left == {"read just inside the line", "old but never read"}
    assert await data_retention.purge_read_notifications(db_session, NOW) == 0


async def test_email_links_go_a_day_after_expiry(db_session, test_user_1):
    expiries = {
        "expired two days ago": NOW - 2 * DAY,
        "expired an hour ago": NOW - timedelta(hours=1),
        "still valid": NOW + DAY,
    }
    for n, (label, expires) in enumerate(expiries.items()):
        db_session.add(
            EmailToken(user_id=test_user_1.id, purpose="reset", token_hash=f"{n:064d}", email=label, expires_at=expires)
        )
    await db_session.commit()
    assert await data_retention.purge_expired_links(db_session, NOW) == 1
    left = {t.email for t in (await db_session.scalars(select(EmailToken))).all()}
    assert left == {"expired an hour ago", "still valid"}
    # A day later the one that expired an hour ago goes too.
    assert await data_retention.purge_expired_links(db_session, NOW + DAY) == 1


async def test_rows_go_in_batches_and_the_daily_run_reports_each_kind(db_session, test_user_1, monkeypatch):
    monkeypatch.setattr(data_retention, "BATCH", 2)
    old = NOW - timedelta(days=data_retention.NOTIFICATION_DAYS + 1)
    db_session.add_all(
        Notification(user_id=test_user_1.id, kind="challenge", payload={}, created_at=old, read_at=old) for _ in range(5)
    )
    await db_session.commit()
    assert await data_retention.purge_old_records(db_session, NOW) == {"notifications": 5, "email_links": 0}
    assert await _count(db_session, Notification) == 0
    assert await data_retention.purge_old_records(db_session, NOW) == {"notifications": 0, "email_links": 0}


def test_the_grace_outlasts_the_guardian_letters_daily_look_back():
    # _guardian_letter counts the links whose expiry is after now + TTL - one day: for any lifetime TTL > 0 that is after
    # now - one day, so a link it may still count is never older than LINK_GRACE past its expiry.
    assert timedelta(seconds=email_links.DAY_S) <= data_retention.LINK_GRACE
