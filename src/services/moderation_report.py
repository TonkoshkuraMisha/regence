# --- FILE: src/services/moderation_report.py ---
"""
Summary of violations for the owner and moderators (task 26.4, "violation reports"): over the last REPORT_DAYS days -
how many reports arrived and were closed, a breakdown by kind and decision, the queue now and the age of the oldest open
report, the number of flagged offenders and the players complained about most often. Source - the reports and users tables;
read-only, changes nothing. Served by GET /moderation/summary (moderator only); the client assembles the texts.

The public transparency report (transparency(), task 36.5, DSA arts. 15 and 24) is the anonymous counterpart for
everyone: notices, automated requests, decisions, objections and the time to a decision over 30 or 365 days, with no
names. Served by GET /moderation/transparency without sign-in, shown on the /transparency page.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.models.moderation import Report
from src.models.user import User

# Summary window in days and how many players with the most reports to show.
REPORT_DAYS = 30
TOP_TARGETS = 5


async def summary(db: AsyncSession, now: datetime | None = None) -> JsonObject:
    """Summary {days, opened, resolved, open_now, oldest_open_hours, by_kind, by_action, cheaters, top_targets}."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=REPORT_DAYS)

    window = (await db.execute(select(Report.kind, Report.status, Report.action).where(Report.created_at >= since))).all()
    by_kind: dict[str, int] = {}
    by_action: dict[str, int] = {}
    for kind, status, action in window:
        by_kind[kind] = by_kind.get(kind, 0) + 1
        if status == "resolved" and action:
            by_action[action] = by_action.get(action, 0) + 1

    open_created = (await db.execute(select(Report.created_at).where(Report.status == "open"))).scalars().all()
    oldest = min(open_created, default=None)
    oldest_hours = None
    if oldest is not None:
        oldest = oldest if oldest.tzinfo else oldest.replace(tzinfo=UTC)
        oldest_hours = int((now - oldest).total_seconds() // 3600)

    cheaters = (await db.execute(select(func.count(User.id)).where(User.is_cheater.is_(True)))).scalar_one()
    # Automatic flag checks and appeals are not counted as people's complaints against a player.
    top = (await db.execute(
        select(User.username, func.count(Report.id).label("n"))
        .join(User, User.id == Report.target_id)
        .where(Report.created_at >= since, Report.kind.in_(("player", "message", "content")))
        .group_by(User.username).order_by(func.count(Report.id).desc(), User.username).limit(TOP_TARGETS)
    )).all()
    return {
        "days": REPORT_DAYS,
        "opened": len(window),
        "resolved": sum(1 for _, status, _ in window if status == "resolved"),
        "open_now": len(open_created),
        "oldest_open_hours": oldest_hours,
        "by_kind": by_kind,
        "by_action": by_action,
        "cheaters": int(cheaters),
        "top_targets": [{"username": name, "reports": int(n)} for name, n in top],
    }


# The public transparency report (task 36.5, EU Digital Services Act arts. 15 and 24): what anyone may see - counts only,
# no names. The periods offered, in days.
TRANSPARENCY_PERIODS = (30, 365)
# Notices from people (a report about a player, a game chat message or a text) and requests raised by automation (the
# civility filter holding a text, the fair-play check asking for a review).
NOTICE_KINDS = ("player", "message", "content")
AUTOMATED_KINDS = ("held", "cheat_review")
# Objections: to a decision on conduct (decision_appeal) and to the fair-play flag (appeal).
APPEAL_KINDS = ("decision_appeal", "appeal")
# Decisions that uphold an objection: the decision is reversed or the flag removed.
UPHELD_ACTIONS = ("overturn", "clear_cheater")
MODERATION_KINDS = NOTICE_KINDS + AUTOMATED_KINDS + APPEAL_KINDS


def _median_hours(pairs: list[tuple[datetime, datetime]]) -> float | None:
    """The median time from a request to its decision, in hours (one decimal); None without decisions."""
    hours = sorted(((_aware(done) - _aware(opened)).total_seconds() / 3600 for opened, done in pairs))
    if not hours:
        return None
    middle = len(hours) // 2
    value = hours[middle] if len(hours) % 2 else (hours[middle - 1] + hours[middle]) / 2
    return round(value, 1)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def transparency(db: AsyncSession, days: int, now: datetime | None = None) -> JsonObject:
    """
    The public moderation report for the last `days` days: notices from people by reason, requests raised by
    automation by kind, decisions by action (sponsor claims and translation suggestions are not moderation and are left
    out), objections filed and upheld, and the median hours from a notice to its decision. Counts only - no player is
    named. Served by GET /moderation/transparency without sign-in; the client builds the texts.
    """
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)
    opened = (await db.execute(select(Report.kind, Report.reason).where(
        Report.created_at >= since, Report.kind.in_(MODERATION_KINDS)))).all()
    decided = (await db.execute(select(Report.kind, Report.action, Report.created_at, Report.resolved_at).where(
        Report.resolved_at >= since, Report.status == "resolved", Report.kind.in_(MODERATION_KINDS)))).all()

    notices_by_reason: dict[str, int] = {}
    automated: dict[str, int] = {}
    appeals_filed = 0
    for kind, reason in opened:
        if kind in NOTICE_KINDS:
            notices_by_reason[reason] = notices_by_reason.get(reason, 0) + 1
        elif kind in AUTOMATED_KINDS:
            automated[kind] = automated.get(kind, 0) + 1
        else:
            appeals_filed += 1
    by_action: dict[str, int] = {}
    for _, action, _, _ in decided:
        if action:
            by_action[action] = by_action.get(action, 0) + 1
    return {
        "days": days,
        "notices": sum(notices_by_reason.values()),
        "notices_by_reason": notices_by_reason,
        "automated": automated,
        "decisions": sum(by_action.values()),
        "decisions_by_action": by_action,
        "appeals_filed": appeals_filed,
        "appeals_upheld": sum(1 for kind, action, _, _ in decided if kind in APPEAL_KINDS and action in UPHELD_ACTIONS),
        "median_hours_to_decision": _median_hours([(created, resolved) for kind, _, created, resolved in decided
                                                   if kind in NOTICE_KINDS and resolved is not None]),
    }
