"""
Custom tournaments (sprint 47, owner decision of 10.12.2026; concept - docs/owner-decisions/README.md, section 15): a
tournament any player may organise. Its games run in an arena row of its own (src/models/arena.py: format, time
control, start, rounds) with the arena engine of src/services/arena.py; this table holds only what the site's schedule
does not have - the organiser, the name and description, who may enter and the participant cap. The rules of creation
are src/services/event_rules.py, the course src/services/events.py.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of

# Who may enter (src/services/event_rules.py, AUDIENCES): "open" - any registered player. Clubs, teams, invitation lists
# and entry codes come with task 47.2.
EVENT_AUDIENCES = ("open",)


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
    # The participant cap the organiser chose, within the organiser's level (event_rules.creation_limits).
    max_players: Mapped[int] = mapped_column(Integer)
    # The organiser cancelled it before the start; a cancelled tournament takes no entries and no longer counts towards
    # the organiser's limit of upcoming tournaments.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
