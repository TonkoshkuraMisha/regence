# --- FILE: src/services/moderation.py ---
"""
Moderation (task 17.4).

* Report: against a player (reason: unfair play, abuse, spam, other) or against a chat message (a copy of the text).
  One open report from one player against another; against oneself - not allowed. Every request a player files
  (reports, appeals, translation suggestions; sponsors.claim too) takes the player's advisory lock
  (REQUEST_LOCK_NAMESPACE) before its "already open?" check, so a double click or two tabs open one (39.93, 39.98).
* The unfair-play flag is set ONLY by a moderator (task 35.5, owner decision 7.5: a false ban is worse than a missed
  cheater). The automation (src/services/anticheat.py) only files a review request (cheat_review) into the queue; a
  flagged player can file an appeal (one open at a time).
* Moderator decisions: dismiss - reject; warn - a warning; chat_ban - disable chat for CHAT_BAN_HOURS;
  mark_cheater - set the flag (a reason is required, NOTE_REQUIRED); clear_cheater - remove the flag (and restore
  trust). The author of the report or appeal receives a "report answer" notification (notification centre, 17.1).
* Audit log (task 35.5): every decision adds a row to moderation_actions (src/models/moderation.ModerationLogEntry) -
  who, what, on which request and player, when, and why (the moderator's note, up to NOTE_MAX characters) - in the
  same transaction as the decision. Rows are never changed; moderators read the latest LOG_LIMIT of them (log()).
* Task 30.3: a report about a specific text - a direct message, a post, a comment (kind="content", subject
  "dm:id" / "post:id" / "comment:id", since task 46.2 also "club:id" - a club's name and description, "homework:id" - a
  club homework, "team:id" - a team name; a copy of the text) in one step;
  something held back by the filter is a request kind="held".
  Decisions on a text: hide - remove it (hide a post, delete a message, a comment and a homework; a club or team name
  becomes HIDDEN_NAME_PREFIX + id and a club description is cleared), release - release the held text; warn and
  chat_ban on a text also remove it. All open requests about the same text are closed together.
* grant_sponsor - confirm a sponsor claim (kind="sponsor_claim", task 25.4, src/services/sponsors.py): the player gets
  the sponsor badge (users.sponsor_since); the decision is accepted only on such a claim.
* accept - accept a suggestion for an interface text (request kind="translation", task 17.7): the decision is only
  recorded in the request, the text in the catalogue is edited by a human.
* Statement of reasons and appeal (the EU Digital Services Act, arts. 17 and 20; docs/owner-decisions/03, 1.12): after
  a decision that penalises a player (PENALTIES: warn, chat_ban, hide) on a report about them or their text, the player
  gets a moderation_action notification - what was done, the reason code and the kind of text - with a "disagree" link.
  Within APPEAL_WINDOW_DAYS they may appeal it once (decision_appeal, kind="decision_appeal", subject "report:<id>"). A
  moderator other than the one who decided reviews it: overturn reverses the decision (the chat ban is lifted, a hidden
  post comes back - a deleted message or comment, or a replaced club or team name, cannot - and the decision's action
  becomes overturn, so it no longer makes the player a violator) or dismiss keeps it.
  Since task 36.5 the statement also carries the moderator's note (the facts and grounds, DSA art. 17(3)): the
  moderator writes it knowing the player reads it. Setting or removing the fair-play flag (FLAG_ACTIONS) sends the
  player a fair_play_flag notice with the note; the flagged player appeals from the moderation page (appeal()).
  Setting the flag also takes the player's rated lobby challenge out of the lobby: published before the flag, it would
  show "rated" while its game would start casual (rating.rated_game at the start; the independent review of task
  53.13). A casual challenge stays, and the player may publish again - a new challenge is casual.
* Report limit (task 36.5): a player files at most REPORTS_PER_WINDOW reports per REPORT_WINDOW_S (the routes apply
  it, src/api/moderation.py) - a flood of reports must not bury the queue or harass a player.

Data: all requests are the reports table (src/models/moderation.py), kinds: player, message, cheat_review, appeal,
translation, content, held, sponsor_claim, decision_appeal. The decision is written into the request itself (status, action,
moderator_id, resolved_at).
There is no separate "warning" record: warn, chat_ban and hide in a closed request within the last 30 days make a player
a "violator" with reduced communication quotas (src/services/civility.py). The chat ban is users.chat_banned_until, the unfair
play flag is users.is_cheater, trust is users.trust_factor. Which decisions are offered for which kind of request
is determined by the client (frontend/src/components/social/ModerationPage.tsx); the server checks only that the decision is in
ACTIONS and that a moderator decides (users.is_moderator). Routes - src/api/moderation.py.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import cast

from redis.exceptions import RedisError
from sqlalchemy import ColumnElement, and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.dialect import dialect_insert, xact_lock
from src.models.arena import Arena
from src.models.base import Base
from src.models.club import Club, ClubAssignment, ClubMember
from src.models.moderation import (
    OPEN_CHEAT_REVIEW_WHERE,
    OWNER_ACTIONS,
    REQUEST_LOCK_NAMESPACE,
    ModerationLogEntry,
    Report,
)
from src.models.social import DirectMessage, Post, PostComment
from src.models.team import Team
from src.models.user import User
from src.services import (
    arena_awards,
    arena_chat,
    game_chat_log,
    notifications,
    rating_ledger,
    sponsors,
    study_room,
    two_factor,
)

logger = logging.getLogger(__name__)

REASONS = ("cheating", "abuse", "spam", "other")  # reasons for a report that a player can choose
ACTIONS = ("dismiss", "warn", "chat_ban", "mark_cheater", "clear_cheater", "accept", "hide", "release",
           "grant_sponsor", "overturn")
# Decisions that penalise the player a request is about: they get a statement of reasons and may appeal (DSA).
PENALTIES = ("warn", "chat_ban", "hide")
# Requests about a player's behaviour or text, whose penalising decisions are explained to the player.
CONDUCT_KINDS = ("player", "message", "content", "held")
# How long after a decision the player may appeal it (DSA art. 20: at least six months).
APPEAL_WINDOW_DAYS = 180
DECISION_APPEAL = "decision_appeal"

TEXT_KINDS = ("content", "held")  # kinds of requests about a specific text: a report or a held text
# What can stand in subject before the colon: the kind of text (task 46.2 added the club texts and the team name - every
# text one player writes for others is reportable; the game and study chats are reported as messages, report()).
SUBJECT_KINDS = ("dm", "post", "comment", "club", "homework", "team")
# A club or team name a moderator hid is replaced by this prefix and the row id ("#17"): a neutral name every channel
# shows at once, unique because ids are, and one a player cannot choose (club_rules.club_name, league.create_team).
HIDDEN_NAME_PREFIX = "#"
LANGUAGES = ("en", "uk")  # languages for which translation suggestions are accepted
CHAT_BAN_HOURS = 24  # for how many hours a chat_ban decision disables communication
# Periodic review of flags (task 26.4): a flag without a human decision for longer than this many days goes back into the
# moderator's queue - the automation may have been wrong, and there must be no "eternal" flag without review.
FLAG_REVIEW_AFTER_DAYS = 60
PERIODIC_CONTEXT = "periodic"
STUDY_CONTEXT = "study:"  # the context of a report on a study room message: "study:<room code>" (task 46.2)
ARENA_CHAT_CONTEXT = "arena:"  # a report on a tournament chat line: "arena:<root arena id>" (arena_chat, 13.12.2026)
RESTORED_TRUST = 100  # trust after the flag is removed: not lower than the starting value of users.trust_factor
# Decisions that need the moderator's reason in the audit log: the unfair-play flag closes arenas and leaderboards and
# takes back the rating of the player's victims, so it is never set without a written "why" (task 35.5).
NOTE_REQUIRED = ("mark_cheater",)
NOTE_MAX = 300  # the longest moderator note (moderation_actions.note)
# How many open requests one queue answer lists, the oldest first (task 39.93: every held text adds one, so the list
# had no bound); the moderator sees the total and the next ones once these are decided.
QUEUE_PAGE = 100
# Decisions on the fair-play flag: the player is told either way, with the moderator's note (task 36.5).
FLAG_ACTIONS = ("mark_cheater", "clear_cheater")
FAIR_PLAY_NOTICE = "fair_play_flag"
# How many reports (about players and about texts together) one player may file per window (task 36.5).
REPORTS_PER_WINDOW = 20
REPORT_WINDOW_S = 24 * 60 * 60
LOG_LIMIT = 100  # how many latest audit log rows GET /moderation/log returns at most


def _now() -> datetime:
    return datetime.now(UTC)


def chat_banned(user: User, now: datetime | None = None) -> bool:
    """
    Whether the communication ban is in effect now (users.chat_banned_until; a time without a zone is treated as UTC).
    Every channel refuses through ensure_may_write (or ban_until, where the refusal is not an exception).
    """
    return ban_until(user, now) is not None


def ban_until(user: User, now: datetime | None = None) -> str | None:
    """When the communication ban in effect ends (ISO, UTC), or None when there is none: the refusal's parameter."""
    until = user.chat_banned_until
    if until is None:
        return None
    until = until.replace(tzinfo=UTC) if until.tzinfo is None else until
    return until.isoformat() if until > (now or _now()) else None


def ensure_may_write(user: User) -> None:
    """
    The one refusal of the communication ban on every channel (task 46.9): writing_banned with ``until``, when it ends -
    the game, tournament and study chats, direct messages, posts and comments, a club's name, description and homework,
    a team's name, a study question, a tournament's announcement. It used to be four codes, none of which said when the
    ban ends.
    """
    until = ban_until(user)
    if until is not None:
        raise DomainError("writing_banned", until=until)


async def report(db: AsyncSession, reporter: User, target: User, kind: str, reason: str, comment: str | None,
                 message_text: str | None = None, game_id: int | None = None, study_code: str | None = None,
                 arena_id: int | None = None) -> Report:
    """
    A report against a player or a chat message. One cannot report oneself; from one player against another there is one open
    report (an open request of any kind counts, including a report on their text; two reports from one reporter at once
    are serialized by an advisory lock, so they do not both pass the check). The comment and the copy of the message
    are truncated to 300 characters. A message report is checked against the server's copy of the game chat
    (game_chat_log, task 39.14): message_verified is true only when the reported player wrote exactly this text in that
    game; a text the server never relayed is kept but marked unverified, so it cannot pass for the player's words.
    A study room message (study_code, task 46.2) is checked the same way against the room's chat and the host's question
    (study_room.said) and the room is kept in the request's context as "study:<code>". A tournament chat line (arena_id -
    the page's arena, a division too) is checked against its tournament's chat (the root's, arena_chat.said) and kept as
    "arena:<root id>"; an arena that does not exist is report_invalid.
    """
    if kind not in ("player", "message") or reason not in REASONS:
        raise DomainError("report_invalid")
    if target.id == reporter.id:
        raise DomainError("report_self")
    text = (message_text or "")[:300] or None
    if arena_id is not None:
        # One chat per tournament: a division's page reports into its root's chat.
        row = await db.get(Arena, arena_id)
        if row is None:
            raise DomainError("report_invalid")
        arena_id = row.parent_id or row.id
    verified = None
    if kind == "message" and text is not None:
        if study_code is not None:
            verified = await study_room.said(study_code, target.id, target.username, message_text or "")
        elif arena_id is not None:
            verified = await arena_chat.said(arena_id, target.id, message_text or "")
        else:
            verified = game_id is not None and await game_chat_log.said(game_id, target.id, message_text or "")
    # One reporter's reports one at a time until the commit (task 39.93): a double click or two tabs each found no open
    # report and both added one. An advisory lock, not the reporter's row: a row lock could deadlock against a moderator's
    # decision that locks the same players by id (rating_ledger), and it is taken after the Redis checks above, so it is
    # held only for the check and the insert.
    await xact_lock(db, REQUEST_LOCK_NAMESPACE, reporter.id)
    exists = await db.scalar(select(Report.id).where(
        Report.reporter_id == reporter.id, Report.target_id == target.id, Report.status == "open"))
    if exists is not None:
        raise DomainError("report_duplicate")
    item = Report(kind=kind, reporter_id=reporter.id, target_id=target.id, reason=reason,
                  comment=" ".join((comment or "").split())[:300] or None,
                  message_text=text, message_verified=verified, game_id=game_id,
                  context=(f"{STUDY_CONTEXT}{study_code}" if study_code
                           else f"{ARENA_CHAT_CONTEXT}{arena_id}" if arena_id is not None else None))
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def periodic_flag_review(db: AsyncSession, now: datetime | None = None) -> int:
    """
    Once a week (celery beat): for every player with the is_cheater flag who has no open review and whose last
    moderator decision on the flag (or last review) is older than FLAG_REVIEW_AFTER_DAYS, creates a cheat_review request
    marked periodic. Returns the number of requests created. The flag itself is not changed - a human decides.
    """
    now = now or _now()
    border = now - timedelta(days=FLAG_REVIEW_AFTER_DAYS)
    flagged = (await db.execute(select(User.id).where(User.is_cheater == True))).scalars().all()  # noqa: E712
    created = 0
    for user_id in flagged:
        open_review = await db.scalar(select(Report.id).where(
            Report.target_id == user_id, Report.kind.in_(("cheat_review", "appeal")), Report.status == "open"))
        if open_review is not None:
            continue
        last = await last_review_moment(db, Report.target_id == user_id, Report.kind.in_(("cheat_review", "appeal")))
        if last is not None and last > border:
            continue
        created += await _open_review(db, user_id, None, PERIODIC_CONTEXT)
    if created:
        await db.commit()
    return created


async def last_review_moment(db: AsyncSession, *where: ColumnElement[bool]) -> datetime | None:
    """When the latest report matching `where` was resolved (or opened, if it is still open), as an aware UTC time; None
    without one. Shared by the periodic flag review and the win-trading sweep (src/services/rating_abuse.py)."""
    last = await db.scalar(select(func.max(func.coalesce(Report.resolved_at, Report.created_at))).where(*where))
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)   # SQLite returns naive values
    return last


async def _open_review(db: AsyncSession, target_id: int, game_id: int | None, context: str | None) -> int:
    """
    Opens an automatic review request unless the player already has an open one; returns 1 if it opened one. One INSERT
    with ON CONFLICT DO NOTHING on uq_reports_open_cheat_review (task 39.57): "check, then add" let two games of the
    player that ended at once both find none and open two requests, and a weekly review racing a game end would fail
    its whole batch on the unique key.
    """
    result = await db.execute(dialect_insert(db, Report).values(
        kind="cheat_review", reporter_id=None, target_id=target_id, reason="auto", game_id=game_id, context=context,
    ).on_conflict_do_nothing(index_elements=["target_id"], index_where=text(OPEN_CHEAT_REVIEW_WHERE)))
    return int(result.rowcount or 0)   # type: ignore[attr-defined]


async def flag_for_review(db: AsyncSession, user: User, game_id: int | None, context: str | None = None) -> int:
    """
    The automation (src/services/anticheat.py, engine_match.py, rating_abuse.py) suspects a player - a review
    request without an author, with reason auto (if there is no open one yet: _open_review). context says why for
    the moderator (a code: "same_ip_engine:N" - engine requests from the player's address, task 42.12;
    "engine_match:<share %>:<positions>" - the moves followed the engine review's first line, task 58.1;
    "win_trading:<games>:<points>:<other account id>" - rating points taken from one opponent over many lopsided
    short games, task 41.6; none - the trust factor fell). The flag itself is not set: only a moderator's
    mark_cheater sets it (task 35.5). Without commit: the calling code saves the request together with the trust
    penalty. Returns 1 when it opened a request, 0 when the player already had an open one.
    """
    return await _open_review(db, user.id, game_id, context)


async def suggest_translation(db: AsyncSession, user: User, language: str, key: str, current: str | None,
                             suggestion: str, context: str | None) -> Report:
    """
    A suggestion to fix an interface text (task 17.7): only in the "translation helper" mode
    (users.translation_helper). Request kind="translation": subject is "language:catalogue key", message_text is the current
    text, comment is the suggestion; the author and the "target" of the request are the player themselves. One open request
    per player per key.
    """
    suggestion = " ".join(suggestion.split())[:300]
    if not user.translation_helper:
        raise DomainError("translation_helper_off")
    if language not in LANGUAGES or not key or not suggestion:
        raise DomainError("report_invalid")
    subject = f"{language}:{key}"[:200]
    await xact_lock(db, REQUEST_LOCK_NAMESPACE, user.id)  # a double click opens one request (task 39.98)
    exists = await db.scalar(select(Report.id).where(
        Report.reporter_id == user.id, Report.kind == "translation", Report.subject == subject, Report.status == "open"))
    if exists is not None:
        raise DomainError("report_duplicate")
    item = Report(kind="translation", reporter_id=user.id, target_id=user.id, reason="other", subject=subject,
                  context=(context or "")[:200] or None, message_text=(current or "")[:300] or None, comment=suggestion)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def appeal(db: AsyncSession, user: User, comment: str | None) -> Report:
    """Appeal of a player flagged for unfair play; one can be open at a time."""
    if not user.is_cheater:
        raise DomainError("appeal_not_flagged")
    await xact_lock(db, REQUEST_LOCK_NAMESPACE, user.id)  # a double click opens one appeal (task 39.98)
    exists = await db.scalar(select(Report.id).where(
        Report.target_id == user.id, Report.kind == "appeal", Report.status == "open"))
    if exists is not None:
        raise DomainError("report_duplicate")
    item = Report(kind="appeal", reporter_id=user.id, target_id=user.id, reason="other",
                  comment=" ".join((comment or "").split())[:300] or None)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


def _decision_of(appeal_item: Report) -> int | None:
    """The id of the decision a decision appeal is about (subject "report:<id>")."""
    prefix, _, number = (appeal_item.subject or "").partition(":")
    return int(number) if prefix == "report" and number.isascii() and number.isdigit() else None


async def decision_appeal(db: AsyncSession, user: User, report_id: int, comment: str | None,
                          now: datetime | None = None) -> Report:
    """
    The player disagrees with a penalising decision against them: one open appeal per decision, within
    APPEAL_WINDOW_DAYS. decision_appeal_invalid - not such a decision, not theirs, or too late.
    """
    decision = await db.get(Report, report_id)
    window = timedelta(days=APPEAL_WINDOW_DAYS)
    if decision is None or decision.target_id != user.id or decision.status != "resolved" \
            or decision.action not in PENALTIES or decision.kind not in CONDUCT_KINDS \
            or decision.resolved_at is None or _aware(decision.resolved_at) + window < (now or _now()):
        raise DomainError("decision_appeal_invalid")
    subject = f"report:{decision.id}"
    await xact_lock(db, REQUEST_LOCK_NAMESPACE, user.id)  # only the target appeals: one lock per player (task 39.98)
    exists = await db.scalar(select(Report.id).where(Report.kind == DECISION_APPEAL, Report.subject == subject))
    if exists is not None:
        raise DomainError("report_duplicate")
    item = Report(kind=DECISION_APPEAL, reporter_id=user.id, target_id=user.id, reason="other", subject=subject,
                  context=decision.action, message_text=decision.message_text,
                  comment=" ".join((comment or "").split())[:300] or None)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


async def _overturn(db: AsyncSession, decision: Report, target: User | None) -> None:
    """
    Reverse a penalising decision: lift its chat ban, bring a hidden post back, mark it overturned. Only this decision's
    ban goes (task 46.3): the player stays banned until the end of the latest other chat ban that still stands - one
    successful appeal used to clear every ban. A decision on a text closed the other open reports about that text with it
    (resolve: the same text, action, moderator and time); they are overturned with it (task 39.166) - left standing, they
    kept the author banned and counted as penalties against them.
    """
    if decision.kind in TEXT_KINDS and decision.subject:
        for sibling in (await db.execute(select(Report).where(
                Report.subject == decision.subject, Report.kind.in_(TEXT_KINDS), Report.action == decision.action,
                Report.moderator_id == decision.moderator_id, Report.resolved_at == decision.resolved_at,
                Report.id != decision.id))).scalars():
            sibling.action = "overturn"
        await db.flush()   # the query for the bans still standing below reads the siblings as overturned
    if target is not None and decision.action == "chat_ban":
        latest = await db.scalar(select(func.max(Report.resolved_at)).where(
            Report.target_id == target.id, Report.action == "chat_ban", Report.id != decision.id))
        until = _aware(latest) + timedelta(hours=CHAT_BAN_HOURS) if latest is not None else None
        target.chat_banned_until = until if until is not None and until > _now() else None
    if decision.subject and decision.kind in TEXT_KINDS:
        try:
            text = await load_text(db, decision.subject)
        except DomainError:
            text = None  # a deleted message or comment cannot come back
        if isinstance(text, Post):
            text.hidden_at = None
    decision.action = "overturn"


async def queue(db: AsyncSession) -> tuple[list[JsonObject], int]:
    """
    The oldest QUEUE_PAGE open requests and the number of all open ones; each request with the names and the total number
    of reports against that player: reports against the player, against a message and against a text over all time, open
    and closed (automation requests about unfair play, appeals and translation suggestions are not counted).
    """
    open_reports = select(Report).where(Report.status == "open").order_by(Report.created_at, Report.id).limit(QUEUE_PAGE)
    rows = (await db.execute(open_reports)).scalars().all()
    total = await db.scalar(select(func.count()).select_from(Report).where(Report.status == "open")) or 0
    names = {u.id: u for u in (await db.execute(
        select(User).where(User.id.in_({r.target_id for r in rows} | {r.reporter_id for r in rows if r.reporter_id}))
    )).scalars()}
    counts: dict[int, int] = {target: count for target, count in (await db.execute(
        select(Report.target_id, func.count()).where(Report.kind.in_(("player", "message", *TEXT_KINDS)),
                                                     Report.target_id.in_({r.target_id for r in rows}))
        .group_by(Report.target_id)
    )).all()}
    result = []
    for r in rows:
        target = names.get(r.target_id)
        result.append({
            "id": r.id, "kind": r.kind, "reason": r.reason, "comment": r.comment, "message_text": r.message_text,
            "message_verified": r.message_verified,
            "subject": r.subject, "context": r.context,
            "game_id": r.game_id, "created_at": r.created_at.isoformat() if r.created_at else None,
            "reporter": names[r.reporter_id].username if r.reporter_id in names else None,
            "target": target.username if target else None,
            "target_is_cheater": bool(target and target.is_cheater),
            "target_trust": target.trust_factor if target else None,
            "reports_on_target": counts.get(r.target_id, 0),
        })
    return result, total


def _closed_with(item: Report, action: str) -> list[ColumnElement[bool]]:
    """
    The requests one decision closes besides the decided one: for a text, the open requests about the same text; for the
    cheater mark, the open reviews and appeals of the same player (resolve closes them at its end).
    """
    groups: list[ColumnElement[bool]] = []
    if item.kind in TEXT_KINDS and item.subject:
        groups.append(and_(Report.subject == item.subject, Report.kind.in_(TEXT_KINDS)))
    if action in ("mark_cheater", "clear_cheater"):
        groups.append(and_(Report.target_id == item.target_id, Report.kind.in_(("cheat_review", "appeal"))))
    return groups


async def _lock_decided(db: AsyncSession, report_id: int, action: str) -> Report | None:
    """
    Locks the decided request together with every open request the decision will close, in id order, before any other
    row (task 45.16). Two moderators deciding the same request, or two requests of one group, at once are then checked
    one after the other: the second finds its request closed instead of applying a decision twice - and, as the
    independent review of #748 showed, locking the decided request alone made a cycle (each held their own request and
    the players, then needed the other's request). The players are locked after the requests (the ledger, id order).
    Returns the decided request read afresh, or None.
    """
    item = await db.get(Report, report_id)   # unlocked: only to learn which group the decision closes
    if item is None:
        return None
    groups = _closed_with(item, action)
    group = or_(Report.id == report_id, and_(Report.status == "open", or_(*groups))) if groups else Report.id == report_id
    locked = (await db.execute(select(Report).where(group).order_by(Report.id).with_for_update()
                               .execution_options(populate_existing=True))).scalars().all()
    return next((row for row in locked if row.id == report_id), None)


async def resolve(db: AsyncSession, moderator: User, report_id: int, action: str, note: str | None = None) -> Report:
    """
    A moderator's decision on a request (values - ACTIONS): reject, warn, disable chat, set or remove the
    unfair-play flag, release or hide a held text. The author of the request receives a notification.

    note is the moderator's reason (whitespace collapsed, up to NOTE_MAX characters); for NOTE_REQUIRED decisions an
    empty note is refused with moderation_note_required. The decision is written to the audit log (moderation_actions)
    in the same transaction.

    Along with the request, the same decision closes: for a text - all open requests about the same text; for
    mark_cheater and clear_cheater - the open reviews and appeals of that player. The report_answer notification is received
    only by the author of the request on which the decision was made (automation requests have no author). A decision on a text
    that is not in ``_apply_to_text`` (for example, dismiss) does not change the text itself.
    """
    two_factor.require_moderator(moderator)
    if action not in ACTIONS:
        raise DomainError("report_invalid")
    note = " ".join((note or "").split())[:NOTE_MAX] or None
    if action in NOTE_REQUIRED and note is None:
        raise DomainError("moderation_note_required")
    item = await _lock_decided(db, report_id, action)
    if item is None or item.status != "open":
        raise DomainError("report_not_found")
    if (action == "grant_sponsor") != (item.kind == "sponsor_claim") and action != "dismiss":
        raise DomainError("report_invalid")  # a sponsor claim is granted or dismissed, nothing else grants the badge
    if (action == "overturn") != (item.kind == DECISION_APPEAL) and action != "dismiss":
        raise DomainError("report_invalid")  # a decision appeal is upheld or dismissed, and only it is
    decision = await db.get(Report, _decision_of(item) or 0) if item.kind == DECISION_APPEAL else None
    if decision is not None and decision.moderator_id == moderator.id:
        raise DomainError("appeal_same_moderator")  # another person reviews an objection (the Terms, section 8)
    target = await db.get(User, item.target_id)
    returned: list[tuple[int, JsonObject | None]] = []
    if decision is not None and action == "overturn":
        await _overturn(db, decision, target)
    if target is not None:
        if action == "grant_sponsor":
            sponsors.grant(target, _now())
        elif action == "chat_ban":
            target.chat_banned_until = _now() + timedelta(hours=CHAT_BAN_HOURS)
        elif action == "mark_cheater":
            # The opponents who lost rating to this player get it back (task 35.4, idempotent ledger rows). The ledger
            # locks this player and the victims together in id order first, and only then is the mark written: a
            # write before it would lock this player's row early and could deadlock with a finishing game (review 2).
            refunds = await rating_ledger.compensate_cheater_victims(db, target.id)
            # Each of them is told, in this same transaction (task 46.6); delivered after the commit below.
            for refund in refunds:
                returned.append((refund.user_id, await notifications.record(
                    db, refund.user_id, "rating_returned",
                    {"category": refund.category, "points": refund.points, "username": refund.username}, commit=False)))
            target.is_cheater = True
            # Their arena places go to the others (task 41.5): the podiums are written again without them.
            await db.flush()
            await arena_awards.revise_for_player(db, target.id)
        elif action == "clear_cheater":
            target.is_cheater = False
            target.trust_factor = max(target.trust_factor, RESTORED_TRUST)
            await db.flush()
            await arena_awards.revise_for_player(db, target.id)
    # One time for the decision and every request it closes with it: _overturn finds a text decision's siblings by it.
    decided_at = _now()
    if item.kind in TEXT_KINDS and item.subject:
        await _apply_to_text(db, item.subject, action)
        for other in (await db.execute(select(Report).where(
                Report.subject == item.subject, Report.kind.in_(TEXT_KINDS), Report.status == "open",
                Report.id != item.id))).scalars():
            other.status, other.action, other.moderator_id, other.resolved_at = "resolved", action, moderator.id, decided_at
    item.status, item.action, item.moderator_id, item.resolved_at = "resolved", action, moderator.id, decided_at
    # The other open requests on the same flag are closed by this same decision.
    if action in ("mark_cheater", "clear_cheater"):
        for other in (await db.execute(select(Report).where(
                Report.target_id == item.target_id, Report.kind.in_(("cheat_review", "appeal")),
                Report.status == "open", Report.id != item.id))).scalars():
            other.status, other.action, other.moderator_id, other.resolved_at = "resolved", action, moderator.id, decided_at
    db.add(ModerationLogEntry(moderator_id=moderator.id, report_id=item.id, target_id=item.target_id, action=action,
                              note=note, created_at=item.resolved_at))
    await db.commit()
    if action == "mark_cheater" and target is not None:
        await _withdraw_rated_challenge(target.id)
    for user_id, notice in returned:
        await notifications.deliver(user_id, notice)
    if item.reporter_id is not None:
        await notifications.push(db, item.reporter_id, "report_answer", {"report_id": item.id, "action": action})
    if action in PENALTIES and item.kind in CONDUCT_KINDS and target is not None and target.id != item.reporter_id:
        # The statement of reasons (DSA art. 17): what was done and why, with the way to disagree.
        kind = (item.subject or "").partition(":")[0] if item.kind in TEXT_KINDS else item.kind
        await notifications.push(db, target.id, "moderation_action",
                                 {"report_id": item.id, "action": action, "reason": item.reason, "about": kind,
                                  "note": note})
    if action in FLAG_ACTIONS and target is not None and target.id != item.reporter_id:
        # The flag closes arenas and leaderboards: the player learns of it at once, with the reason (DSA art. 17).
        await notifications.push(db, target.id, FAIR_PLAY_NOTICE, {"action": action, "note": note})
    return item


async def _withdraw_rated_challenge(user_id: int) -> None:
    """
    A newly flagged player's rated lobby challenge leaves the lobby (matchmaker.withdraw_rated_challenge). It runs after
    the commit: a game accepted meanwhile reads the flag and starts casual anyway. A Redis failure only leaves the
    challenge until it is accepted or withdrawn - a casual game either way - so it is logged, not raised over a decision
    already made.
    """
    from src.services.matchmaker import matchmaker

    try:
        await matchmaker.withdraw_rated_challenge(user_id)
    except (RedisError, OSError):
        logger.warning("Could not withdraw the rated lobby challenge of newly flagged player %s", user_id, exc_info=True)


def log_owner_action(db: AsyncSession, action: str, target: User, script: str) -> None:
    """
    An audit row for the owner's action through a server script (gate G-9): no moderator, no request, the script's name
    as the note. Added to the caller's session, so it is committed - or rolled back - with the action itself.
    """
    if action not in OWNER_ACTIONS:
        raise ValueError(f"not an owner action: {action}")
    db.add(ModerationLogEntry(moderator_id=None, report_id=None, target_id=target.id, action=action,
                              note=f"owner: {script}"))


async def log(db: AsyncSession, moderator: User, limit: int = LOG_LIMIT) -> list[JsonObject]:
    """
    The latest rows of the audit log, newest first (at most LOG_LIMIT): who decided, what, on which request and
    player, when, and the moderator's note. Moderators only (moderator_only); names of deleted accounts are None.
    """
    two_factor.require_moderator(moderator)
    rows = (await db.execute(select(ModerationLogEntry).order_by(
        ModerationLogEntry.created_at.desc(), ModerationLogEntry.id.desc()).limit(min(limit, LOG_LIMIT)))).scalars().all()
    ids = {r.moderator_id for r in rows} | {r.target_id for r in rows}
    names = {u.id: u.username for u in (await db.execute(select(User).where(User.id.in_(ids - {None})))).scalars()}
    return [{
        "id": r.id, "report_id": r.report_id, "action": r.action, "note": r.note,
        "moderator": names.get(r.moderator_id) if r.moderator_id else None,
        "by_owner": r.action in OWNER_ACTIONS,
        "target": names.get(r.target_id) if r.target_id else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


def _parse_subject(subject: str) -> tuple[str, int]:
    """Reference to a text "kind:id" (kind - from SUBJECT_KINDS) -> (kind, id); any other format - refusal report_invalid."""
    kind, _, raw = (subject or "").partition(":")
    if kind not in SUBJECT_KINDS or not (raw.isascii() and raw.isdigit()):
        raise DomainError("report_invalid")
    return kind, int(raw)


# A text that can be reported (report_text) and decided on (_apply_to_text).
ReportedText = DirectMessage | Post | PostComment | Club | ClubAssignment | Team
# The table behind each subject kind (SUBJECT_KINDS): a new kind of reportable text is one entry here.
_TEXT_MODELS: dict[str, type[Base]] = {"dm": DirectMessage, "post": Post, "comment": PostComment, "club": Club,
                                               "homework": ClubAssignment, "team": Team}


async def load_text(db: AsyncSession, subject: str) -> ReportedText:
    """The text that was reported, by the subject reference of the form "kind:id" (_TEXT_MODELS)."""
    kind, key = _parse_subject(subject)
    item = await db.get(_TEXT_MODELS[kind], key)
    if item is None:
        raise DomainError("report_not_found")
    return cast(ReportedText, item)


async def _author(db: AsyncSession, item: ReportedText) -> int | None:
    """Who wrote the text: the sender or author; a club and its homework - the coach; a team name - its owner."""
    if isinstance(item, DirectMessage):
        return item.sender_id
    if isinstance(item, Post | PostComment):
        return item.author_id
    if isinstance(item, Club):
        return item.coach_id
    if isinstance(item, Team):
        return item.owner_id
    coach_id: int | None = await db.scalar(select(Club.coach_id).where(Club.id == item.club_id))
    return coach_id


def _body(item: ReportedText) -> str:
    """The words of the text, copied into the request so it stays understandable after the text changes or goes."""
    if isinstance(item, Club):
        parts = [item.name, item.about]
    elif isinstance(item, ClubAssignment):
        parts = [item.title, item.note]
    elif isinstance(item, Team):
        parts = [item.name]
    else:
        parts = [item.body or ""]
    return "\n".join(part for part in parts if part)


async def _in_club(db: AsyncSession, club_id: int, user_id: int) -> bool:
    """A confirmed member of the club (a child waiting for the guardian does not see the club yet) or its coach."""
    member = await db.scalar(select(ClubMember.id).where(
        ClubMember.club_id == club_id, ClubMember.user_id == user_id, ClubMember.pending_guardian == False))  # noqa: E712
    return member is not None or await db.scalar(select(Club.id).where(
        Club.id == club_id, Club.coach_id == user_id)) is not None


async def _can_see(db: AsyncSession, item: ReportedText, user: User) -> bool:
    """
    Whether the player can see the text they report: a direct message - only its recipient; a post and a comment -
    if not hidden and not held (for a comment - and its post too); a club - its members, or anyone while it is in the
    public catalogue; a homework - the club's members; a team name - anyone (the league table is public). One can
    report only what one sees.
    """
    if isinstance(item, DirectMessage):
        return item.recipient_id == user.id and not item.held
    if isinstance(item, Post):
        return item.hidden_at is None and not item.held
    if isinstance(item, PostComment):
        post = await db.get(Post, item.post_id)
        return not item.held and post is not None and post.hidden_at is None and not post.held
    if isinstance(item, Club):
        return item.listed or await _in_club(db, item.id, user.id)
    if isinstance(item, ClubAssignment):
        # A deleted homework is empty: nothing to judge (task 39.248), as when it was deleted for real.
        return item.deleted_at is None and await _in_club(db, item.club_id, user.id)
    return True


async def report_text(db: AsyncSession, reporter: User, subject: str, reason: str) -> Report:
    """
    A report on a text (SUBJECT_KINDS) in one step: the text (first 300 characters) is copied into the request -
    it stays understandable even if the author deletes the text. One cannot report one's own text; from a player on one
    text there is one open report.
    """
    if reason not in REASONS:
        raise DomainError("report_invalid")
    item = await load_text(db, subject)
    author_id = await _author(db, item)
    if author_id is None:
        raise DomainError("report_not_found")
    if author_id == reporter.id:
        raise DomainError("report_self")
    if not await _can_see(db, item, reporter):
        raise DomainError("report_not_found")
    kind, key = _parse_subject(subject)
    normalized = f"{kind}:{key}"
    # The same lock as report (task 39.98): a double click opens one request, and a report on the player and one on
    # their text are ordered, so whichever comes second sees the first.
    await xact_lock(db, REQUEST_LOCK_NAMESPACE, reporter.id)
    exists = await db.scalar(select(Report.id).where(
        Report.reporter_id == reporter.id, Report.subject == normalized, Report.status == "open"))
    if exists is not None:
        raise DomainError("report_duplicate")
    report = Report(kind="content", reporter_id=reporter.id, target_id=author_id, reason=reason, subject=normalized,
                    message_text=_body(item)[:300] or None)
    db.add(report)
    await db.commit()
    await db.refresh(report)
    return report


async def _apply_to_text(db: AsyncSession, subject: str, action: str) -> None:
    """
    Applies the decision to the text itself: release lifts the hold; hide, warn and chat_ban remove the text -
    a post is hidden (hidden_at), a direct message and a comment are deleted, a homework is erased (ClubAssignment.erase:
    it still counts toward the club's day, task 39.248), a club or team name becomes HIDDEN_NAME_PREFIX + id (a club also
    loses its description). Other decisions do not touch the text.
    """
    try:
        item = await load_text(db, subject)
    except DomainError:
        return  # the text was already deleted by its author - the decision concerns only the player
    if action == "release":
        if isinstance(item, DirectMessage | Post | PostComment):
            item.held = False
    elif action in ("hide", "warn", "chat_ban"):
        if isinstance(item, Post):
            item.hidden_at = _now()
            item.held = False
        elif isinstance(item, Club):
            item.name, item.about = f"{HIDDEN_NAME_PREFIX}{item.id}", ""
        elif isinstance(item, Team):
            item.name = f"{HIDDEN_NAME_PREFIX}{item.id}"
        elif isinstance(item, ClubAssignment):
            # Locked and read afresh, as clubs.unassign does: a coach's delete at the same moment may have erased or
            # purged the row, and a stale UPDATE would then match nothing (StaleDataError, re-review of #1920).
            locked = await db.scalar(select(ClubAssignment).where(ClubAssignment.id == item.id).with_for_update()
                                     .execution_options(populate_existing=True))
            if locked is not None and locked.deleted_at is None:
                locked.erase(_now())
        else:
            await db.delete(item)
