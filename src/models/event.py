"""
Custom tournaments (sprint 47, owner decision of 10.12.2026; concept - docs/owner-decisions/README.md, section 15): a
tournament any player may organise. Its games run in an arena row of its own (src/models/arena.py: format, time
control, start, rounds) with the arena engine of src/services/arena.py; this table holds only what the site's schedule
does not have - the organiser, the name and description, who may enter and the participant cap, the organiser's log
(EventAction, task 47.5: what the organiser did, shown to the players) and a Swiss's forbidden pairs (EventForbiddenPair,
task 47.3c: two entered players the organiser keeps apart). The rules of creation are src/services/event_rules.py, the
course src/services/events.py.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of

# Who may enter (task 47.2; the checks - src/services/events.py, AUDIENCE_CHECKS): "open" - any registered player; "club" -
# the coach and students of the club audience_ref; "team" - the members of the league team audience_ref; "invited" - the
# players of event_invites; "code" - whoever gives entry_code. Never by rating or strength (CLAUDE.md, rule 7). The
# organiser may always enter their own tournament.
EVENT_AUDIENCES = ("open", "club", "team", "invited", "code")
# What the organiser's log records (task 47.5; owner decision of 10.12.2026, section 15.7: the players see every action of
# the organiser): the tournament announced, cancelled before its start, a player removed with a reason, a pair of players
# forbidden to meet or allowed again (task 47.3c; the log names no players for these - the pairs are the organiser's,
# the players see only that the pairing was changed), and a player the site withdrew after the no-shows of
# event_rules.NO_SHOWS_TO_WITHDRAW (task 47.5e; no actor, reason no_show; unlike "removed" it does not bar a return). A
# new action is one entry here (with a migration of the check constraint) and its text in the client catalogues.
EVENT_ACTIONS = ("created", "cancelled", "removed", "pair_forbidden", "pair_allowed", "withdrawn")
# Why the organiser removed a player - a code, never free text (a child organises too, and the log is public to the
# players): did not show up, behaviour, the player asked, another reason. The service checks a request against it.
REMOVE_REASONS = ("no_show", "conduct", "request", "other")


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
    # A Swiss's tie-breaks in the organiser's order, codes of src/services/tiebreaks.py joined by commas (task 47.3);
    # a Swiss announced since stores its order (the default when none was chosen), an empty Swiss value (announced
    # before) reads as the default order (tiebreaks.stored_order); an arena stores none and ranks by its own rule.
    tiebreaks: Mapped[str] = mapped_column(String(120), default="", server_default="")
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


class EventAction(Base):
    """One entry of a tournament's organiser log: who acted, what they did, to whom and why; never edited."""
    __tablename__ = "event_actions"
    __table_args__ = (one_of("event_actions", "kind", EVENT_ACTIONS),
                      one_of("event_actions", "reason", REMOVE_REASONS))

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    # The organiser who acted; an erased account leaves the entry without a name.
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
                                                 index=True)
    kind: Mapped[str] = mapped_column(String(16))
    # The player the action was about ("removed"); an erased account leaves the entry without a name. Indexed: entry
    # looks up whether the player was removed.
    target_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
                                                  index=True)
    reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EventForbiddenPair(Base):
    """
    Two entered players of a custom Swiss its organiser keeps apart (task 47.3c; owner decision of 10.12.2026, section
    15.2: siblings, players of one coach): the pairing does not put them together while any other complete pairing
    exists (src/services/swiss_pairing.py, criterion 0). Named by the entries (arena_players), as the organiser's list
    names them - a hidden child's account id never reaches the organiser; an entry deleted (left before the start)
    takes its pairs with it. The smaller entry id is first, so a pair is stored once.
    """
    __tablename__ = "event_forbidden_pairs"
    __table_args__ = (UniqueConstraint("event_id", "first_entry", "second_entry", name="uq_event_forbidden_pairs_pair"),
                      CheckConstraint("first_entry < second_entry", name="ck_event_forbidden_pairs_order"))

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    first_entry: Mapped[int] = mapped_column(ForeignKey("arena_players.id", ondelete="CASCADE"), index=True)
    second_entry: Mapped[int] = mapped_column(ForeignKey("arena_players.id", ondelete="CASCADE"), index=True)
