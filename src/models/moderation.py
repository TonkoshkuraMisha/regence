# --- FILE: src/models/moderation.py ---
"""
Moderation (task 17.4): player reports (about a player or a chat message), automatic requests to review the unfair-play flag
and appeals; since task 30.3 also reports about a specific text (a direct message, a post,
a comment) and texts held by the insult filter; since 17.7 - suggestions to fix a translation. The queue is
worked by a moderator (users.is_moderator), the decision is a code (src/services/moderation.py). Since task 35.5 every
decision is also a row of the append-only audit log moderation_actions (ModerationLogEntry).
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of

# Kinds of requests to a moderator (src/services/moderation.py, civility.py).
REPORT_KINDS = ("player", "message", "cheat_review", "appeal", "translation", "content", "held", "sponsor_claim",
                "decision_appeal")
# Reasons: those chosen by the player (moderation.REASONS) and "auto" - a request from automation.
REPORT_REASONS = ("cheating", "abuse", "spam", "other", "auto")
REPORT_STATUSES = ("open", "resolved")
# Moderator decisions (moderation.ACTIONS); NULL - the request has not been reviewed yet.
REPORT_ACTIONS = ("dismiss", "warn", "chat_ban", "mark_cheater", "clear_cheater", "accept", "hide", "release",
                  "grant_sponsor", "overturn")
# The owner's actions through the server scripts (gate G-9: admin actions leave an audit row): appointing or dismissing a
# moderator, a two-step or guardian-code reset, checking or unchecking a coach. They have no request and no moderator.
OWNER_ACTIONS = ("appoint_mod", "revoke_mod", "reset_2fa", "reset_guardian", "verify_coach", "unverify_coach")
# Everything the audit log may record.
LOG_ACTIONS = REPORT_ACTIONS + OWNER_ACTIONS


# The rows of uq_reports_open_cheat_review: the open automatic review requests.
OPEN_CHEAT_REVIEW_WHERE = "kind = 'cheat_review' AND status = 'open'"

# The advisory-lock namespace (src/db/dialect.xact_lock) that serializes one player's own requests - reports, appeals,
# translation suggestions, sponsor claims - so each "no such request open yet" check sees the one before it (tasks
# 39.93, 39.98). Kept with the table so that both moderation and sponsors (which moderation imports) can name it.
REQUEST_LOCK_NAMESPACE = 3993


class Report(Base):
    """
    A request in the moderator's queue: a player report, an automatic unfair-play flag check, an appeal or
    a held text. The decision is recorded as a code.
    """
    __tablename__ = "reports"
    __table_args__ = (
        one_of("reports", "kind", REPORT_KINDS),
        one_of("reports", "reason", REPORT_REASONS),
        one_of("reports", "status", REPORT_STATUSES),
        one_of("reports", "action", REPORT_ACTIONS),
        # At most one open automatic review request per player (task 39.57): moderation.flag_for_review inserts with
        # ON CONFLICT DO NOTHING on this index, so two games ending at once do not open two.
        Index("uq_reports_open_cheat_review", "target_id", unique=True,
              postgresql_where=text(OPEN_CHEAT_REVIEW_WHERE), sqlite_where=text(OPEN_CHEAT_REVIEW_WHERE)),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # player | message | cheat_review (automatic on a flag) | appeal (an appeal against the flag) |
    # translation (a suggestion to fix an interface text, task 17.7) | content (a report about a direct message,
    # post or comment, task 30.3) | held (the text is held by the insult filter, src/services/civility.py) |
    # sponsor_claim (a player says they supported the project, task 25.4: subject - the way, comment - the reference) |
    # decision_appeal (the author disagrees with a moderator's decision against them, DSA: subject - "report:<id>" of
    # that decision, context - its action)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    reporter_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    target_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # cheating | abuse | spam | other | auto
    reason: Mapped[str] = mapped_column(String(16))
    # The reporter's text and a copy of a chat message (human input - for the moderator, not interface strings).
    comment: Mapped[str | None] = mapped_column(String(300), nullable=True)
    message_text: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # A game chat message report (kind "message"): whether the server's copy of the chat holds this text from the
    # reported player (src/services/game_chat_log.py, task 39.14) - false is shown to the moderator as "not verified";
    # null for texts the server recorded itself (held, content) and for reports filed before the check.
    message_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # For translation: the catalogue "language:key" and the page where it was suggested (context). For content and held subject
    # is
    # a reference to the text: "dm:id", "post:id" or "comment:id".
    subject: Mapped[str | None] = mapped_column(String(200), nullable=True)
    context: Mapped[str | None] = mapped_column(String(200), nullable=True)
    game_id: Mapped[int | None] = mapped_column(ForeignKey("games.id", ondelete="SET NULL"), nullable=True, index=True)
    # open | resolved
    status: Mapped[str] = mapped_column(String(16), default="open", server_default="open", index=True)
    # The decision (moderation.ACTIONS): dismiss | warn | chat_ban | mark_cheater | clear_cheater | accept (for
    # translation) | hide (remove the text) | release (release the held text) | overturn (a decision appeal upheld; the
    # decision it overturned gets overturn too, so it no longer counts against the player)
    action: Mapped[str | None] = mapped_column(String(16), nullable=True)
    moderator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ModerationLogEntry(Base):
    """
    The audit log of moderator actions (task 35.5, the engineering standard 5.10: "decision with reasons -> audit log"):
    one row per decision - who (moderator_id), what (action on report_id about target_id), when (created_at) and why
    (note, the moderator's own words). Rows are only ever added: the report row keeps just its latest state (an upheld
    decision appeal rewrites the decision's action to overturn), the log keeps every step. Written by
    src/services/moderation.resolve in the same transaction as the decision, and by the owner's scripts (OWNER_ACTIONS,
    moderation.log_owner_action: no moderator, no request); read by GET /moderation/log.
    A deleted account leaves its rows with the id set to NULL, so the history of decisions stays complete.
    """
    __tablename__ = "moderation_actions"
    __table_args__ = (one_of("moderation_actions", "action", LOG_ACTIONS),)

    id: Mapped[int] = mapped_column(primary_key=True)
    moderator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id", ondelete="SET NULL"), nullable=True, index=True)
    target_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(16))
    # The moderator's reason in their own words (human input for other moderators, not an interface string).
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
