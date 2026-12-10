"""
Custom tournaments (sprint 47, owner decision of 10.12.2026; concept - docs/owner-decisions/README.md, section 15): a
tournament any player may organise. Its games run in an arena row of its own (src/models/arena.py: format, time
control, start, rounds) with the arena engine of src/services/arena.py; this table holds only what the site's schedule
does not have - the organiser, the name and description, who may enter and the participant cap. The rules of creation
are src/services/event_rules.py, the course src/services/events.py.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of

# Who may enter (task 47.2; the checks - src/services/events.py, AUDIENCE_CHECKS): "open" - any registered player; "club" -
# the coach and students of the club audience_ref; "team" - the members of the league team audience_ref; "invited" - the
# players of event_invites; "code" - whoever gives entry_code. Never by rating or strength (CLAUDE.md, rule 7). The
# organiser may always enter their own tournament.
EVENT_AUDIENCES = ("open", "club", "team", "invited", "code")


class Event(Base):
    """A custom tournament: its organiser, name, audience and cap; the games and the table are its arena's."""
    __tablename__ = "events"
    __table_args__ = (one_of("events", "audience", EVENT_AUDIENCES),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # The arena row the tournament runs in, one per tournament.
    arena_id: Mapped[int] = mapped_column(ForeignKey("arenas.id", ondelete="CASCADE"), unique=True)
    # The organiser; an erased account leaves the tournament without one (the players' results stay).
    organizer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
                                                     index=True)
    title: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(String(1000), default="", server_default="")
    audience: Mapped[str] = mapped_column(String(16), default="open", server_default="open")
    # The club or the team of the "club" and "team" audiences (no foreign key: it points to one of two tables). A club or
    # team deleted later leaves only the organiser able to enter.
    audience_ref: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The entry code of the "code" audience (club_rules.new_code); the organiser sees it on the card and shares it.
    entry_code: Mapped[str | None] = mapped_column(String(12), nullable=True)
    # Check-in (task 47.4): minutes before the start when presence is confirmed; 0 - none, everyone who entered plays.
    checkin_minutes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # A Swiss takes new players while its current round is at most this one (0 - only before the start); they are paired
    # from the next round with the points they have.
    late_rounds: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # A Swiss's pause between rounds, seconds (task 47.4b): the next round opens this long after the last game of the
    # previous one (checked by the minute's beat task, so up to a minute later); 0 - at once.
    round_gap_s: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # The participant cap the organiser chose, within the organiser's level (event_rules.max_players).
    max_players: Mapped[int] = mapped_column(Integer)
    # The organiser cancelled it before the start; a cancelled tournament takes no entries and no longer counts towards
    # the organiser's limit of upcoming tournaments.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EventInvite(Base):
    """A player invited to a tournament of the "invited" audience."""
    __tablename__ = "event_invites"
    __table_args__ = (UniqueConstraint("event_id", "user_id", name="uq_event_invites_pair"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
