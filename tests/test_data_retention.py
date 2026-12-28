"""
Retention (owner decision 15.12.2026, src/services/data_retention.py): read notifications go NOTIFICATION_DAYS after
reading, unread ones stay; e-mail links go LINK_GRACE after expiry, live ones stay; puzzle attempts go after
ATTEMPT_DAYS, folded into totals so that the solved count, the skill map and the streak a player sees do not move. Time
is the test's input: each rule is checked a moment before and a moment after its line. Rows go in batches, and a second
run finds nothing.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from src.models.email_token import EmailToken
from src.models.puzzle import ALL_THEMES, Puzzle, PuzzleAttempt, PuzzleTheme
from src.models.social import Notification
from src.services import achievements, data_retention, email_links, puzzles, skills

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
    assert await data_retention.purge_old_records(db_session, NOW) == {"notifications": 5, "email_links": 0,
                                                                       "puzzle_attempts": 0}
    assert await _count(db_session, Notification) == 0
    assert await data_retention.purge_old_records(db_session, NOW) == {"notifications": 0, "email_links": 0,
                                                                       "puzzle_attempts": 0}


def test_the_grace_outlasts_the_guardian_letters_daily_look_back():
    # _guardian_letter counts the links whose expiry is after now + TTL - one day: for any lifetime TTL > 0 that is after
    # now - one day, so a link it may still count is never older than LINK_GRACE past its expiry.
    assert timedelta(seconds=email_links.DAY_S) <= data_retention.LINK_GRACE


# --- Puzzle attempts: folded into totals after ATTEMPT_DAYS, so the visible numbers stay (owner decision 15.12.2026) ---


def test_fold_counts_by_theme_and_keeps_the_newest_clean_tail():
    rows = [(1, 10, True, 0), (1, 11, False, 0), (1, 10, True, 0), (1, 10, True, 1), (1, 11, True, 0), (2, 10, True, 0)]
    totals = data_retention._fold(rows, {10: ["fork"], 11: ["fork", "pin"]})
    assert totals[(1, ALL_THEMES)] == [5, 4, 1]       # five attempts, four solved, one clean at the newest end
    assert totals[(1, "fork")] == [5, 4, 0] and totals[(1, "pin")] == [2, 1, 0]
    assert totals[(2, ALL_THEMES)] == [1, 1, 1] and totals[(2, "fork")] == [1, 1, 0]


async def _visible(db, user) -> tuple[int, list, int]:
    """What a player sees from the attempts: the achievements' solved count, the skill map, the streak."""
    metrics = await achievements._metrics(db, user)
    sections, weakest = await skills.tactics(db, user.id)
    return metrics["puzzles"], [sections, weakest], await puzzles.streak(db, user.id)


async def test_year_old_attempts_go_and_the_players_numbers_stay(db_session, test_user_1, test_user_2, monkeypatch):
    monkeypatch.setattr(data_retention, "BATCH", 3)      # several batches: the totals are added to, not overwritten
    monkeypatch.setattr(data_retention, "UPSERT_ROWS", 2)   # and several upserts per batch (the bind parameter limit)
    line = NOW - timedelta(days=data_retention.ATTEMPT_DAYS)
    ids = {}
    for index, theme in enumerate(("fork", "pin")):
        puzzle = Puzzle(source="lichess", source_id=f"r{index}", fen="8/8/8/8/8/8/8/K6k w - - 0 1", moves="a1a2", rating=1500)
        db_session.add(puzzle)
        await db_session.flush()
        db_session.add(PuzzleTheme(puzzle_id=puzzle.id, theme=theme, rating=puzzle.rating))
        ids[theme] = puzzle.id
    # Player 1: a failure long ago, then clean solves across the line - the streak runs into the folded attempts.
    # Player 2: a clean old run, broken by a recent failure - the streak is 0 before and after.
    history = {
        test_user_1.id: [("pin", False, 0, 40), ("fork", True, 0, 30), ("fork", True, 0, 20), ("pin", True, 0, 10),
                         ("fork", True, 0, -5), ("pin", True, 0, -10), ("fork", True, 0, -40)],
        test_user_2.id: [("fork", True, 0, 50), ("fork", True, 0, 45), ("pin", False, 0, -20), ("fork", True, 1, -25)],
    }
    for user_id, attempts in history.items():
        for theme, solved, hints, days_past_line in attempts:
            db_session.add(PuzzleAttempt(user_id=user_id, puzzle_id=ids[theme], solved=solved, hints_used=hints,
                                         rating_before=1500, rating_after=1500,
                                         created_at=line - timedelta(days=days_past_line)))
    await db_session.commit()
    before = {user.id: await _visible(db_session, user) for user in (test_user_1, test_user_2)}
    assert before[test_user_1.id][2] == 6 and before[test_user_2.id][2] == 0

    assert await data_retention.fold_old_attempts(db_session, NOW) == 6
    assert await _count(db_session, PuzzleAttempt) == 5
    for user in (test_user_1, test_user_2):
        assert await _visible(db_session, user) == before[user.id]
    assert await data_retention.fold_old_attempts(db_session, NOW) == 0     # a second run finds nothing

    # A year later everything is folded, and still nothing a player sees has moved.
    assert await data_retention.fold_old_attempts(db_session, NOW + timedelta(days=60)) == 5
    for user in (test_user_1, test_user_2):
        assert await _visible(db_session, user) == before[user.id]
    assert (await data_retention.purge_old_records(db_session, NOW))["puzzle_attempts"] == 0
