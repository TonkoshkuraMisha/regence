"""
Coaching clubs (task 25.3): a club led by a coach, its students and its homework. The rules - src/services/club_rules.py,
the flow - src/services/clubs.py. A player may lead several clubs and be a student of several clubs; the coach is not a
member row. Student progress is not stored here: it is read from the existing progress tables
(src/services/course_progress.py).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, false, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class Club(Base):
    """A coaching club: a name, a description, the coach and the invite code students join with."""
    __tablename__ = "clubs"

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Player text (not an interface string).
    name: Mapped[str] = mapped_column(String(40))
    about: Mapped[str] = mapped_column(String(300), default="", server_default="")
    # club_rules.new_code; the coach may replace it, so an old link stops working.
    invite_code: Mapped[str] = mapped_column(String(12), unique=True)
    # The coach's choice (task 26.2): a listed club is in the public catalogue and anyone may join it without the code.
    listed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # The club table for an outside site (task 41.34, src/services/club_table.py): only the SHA-256 of the coach's key is
    # kept (the key itself is shown to the coach once); null - no key, the table is not served.
    table_key_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    table_key_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ClubMember(Base):
    """A student of a club."""
    __tablename__ = "club_members"
    __table_args__ = (UniqueConstraint("club_id", "user_id", name="uq_club_member"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(Integer, ForeignKey("clubs.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # A player in kid mode joins only once a guardian confirms by the e-mailed link (task 36.2b): until then the row is
    # pending - the coach does not see the child and the child does not see the club (src/services/clubs.py).
    pending_guardian: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    # When the guardian allowed a child's results in the club table for an outside site (task 41.34): a child in kid mode
    # is in that table only once this is set; adults need no consent. Null - not allowed (or not asked).
    table_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ClubAssignment(Base):
    """A homework: a title, the coach's note, an optional due date and the exercises (club_rules.items)."""
    __tablename__ = "club_assignments"

    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(Integer, ForeignKey("clubs.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(80))
    note: Mapped[str] = mapped_column(String(500), default="", server_default="")
    # A list of {kind, id} - the Activity of frontend/src/content/programs.ts.
    items: Mapped[list[Any]] = mapped_column(JSON)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # When the coach or a moderator deleted it (task 39.248). The row stays, emptied, for the day's cap: deleted for
    # real, a homework no longer counted, and a create-delete loop notified every student without end. Hidden from every
    # list and from reports; purged by the club's next delete once outside the window (clubs.unassign).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def erase(self, now: datetime) -> None:
        """
        Deletes the homework for everyone but the day's cap: stamps deleted_at and empties the text, the exercises and the
        due date - the one way to delete it, for the coach (clubs.unassign) and a moderator (moderation._apply_to_text).
        The title stays in the notifications already sent to the students.
        """
        self.deleted_at, self.title, self.note, self.items, self.due_at = now, "", "", [], None
