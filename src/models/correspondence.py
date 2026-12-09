"""
Correspondence games (task 17.2, owner decision 28.11.2026): games without a live clock where each move is due within
a number of days. They are not games of the live engine (src/services/game_state.py keeps one game in progress per
player in Redis, with clocks in milliseconds): a correspondence game lives only in PostgreSQL, a player may have many at
once, and the deadline of the side to move is checked by a scheduled task (src/services/correspondence.py).

* correspondence_challenges - an offer of a game: to one player (to_id) or open to anyone (to_id NULL), with the days
  per move and the colour the author wants;
* correspondence_games - a game in progress or finished: the moves (UCI separated by spaces) and the current position,
  the deadline of the side to move, a pending draw offer, the result. When the game ends, a finished copy is written to
  games (game_id): the archive, the game review and personal puzzles work with it like with any other game.
* correspondence_vacations - a vacation a player booked (task 35.19, owner decision 03.12.2026: 14 days a year): from
  starts_at for days whole days the player's deadlines do not run;
* simuls, simul_entries - simultaneous exhibitions (src/services/simuls.py): a host, the players who joined, and once
  it starts one correspondence_games row per player with simul_id and no deadline (days_per_move NULL).
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of
from src.models.game_outcome import FINISHED_RESULTS, check_sql

CORRESPONDENCE_STATUSES = ("active", "finished")
CHALLENGE_COLORS = ("white", "black", "random")
COLORS = ("white", "black")
CORRESPONDENCE_RESULTS = FINISHED_RESULTS
SIMUL_STATUSES = ("open", "running", "finished")


class Simul(Base):
    """A simultaneous exhibition: the host, the host's colour on every board, how many boards, and its stage."""
    __tablename__ = "simuls"
    __table_args__ = (
        one_of("simuls", "status", SIMUL_STATUSES),
        one_of("simuls", "host_color", COLORS),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    host_color: Mapped[str] = mapped_column(String(5), default="white", server_default="white")
    max_boards: Mapped[int] = mapped_column(Integer)
    # open (players join) | running (boards are played) | finished (the last board ended).
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SimulEntry(Base):
    """A player who joined a simul while it was open."""
    __tablename__ = "simul_entries"
    __table_args__ = (UniqueConstraint("simul_id", "user_id", name="uq_simul_entry"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    simul_id: Mapped[int] = mapped_column(Integer, ForeignKey("simuls.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CorrespondenceChallenge(Base):
    """An offer of a correspondence game: to a player or open (to_id NULL); accepting it creates the game."""
    __tablename__ = "correspondence_challenges"
    __table_args__ = (
        one_of("correspondence_challenges", "color", CHALLENGE_COLORS),
        # One waiting challenge from a player to a given addressee (task 45.17; the database keeps it since 39.57).
        Index("uq_correspondence_challenges_pair", "from_id", "to_id", unique=True,
              postgresql_where=text("to_id IS NOT NULL"), sqlite_where=text("to_id IS NOT NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    from_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    to_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True,
                                              index=True)
    days_per_move: Mapped[int] = mapped_column(Integer)
    # The colour the author wants: white | black | random.
    color: Mapped[str] = mapped_column(String(6), default="random", server_default="random")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CorrespondenceGame(Base):
    """A correspondence game: moves, position, the deadline of the side to move and, at the end, the result."""
    __tablename__ = "correspondence_games"
    __table_args__ = (
        one_of("correspondence_games", "status", CORRESPONDENCE_STATUSES),
        one_of("correspondence_games", "result", CORRESPONDENCE_RESULTS),
        # The (result, termination) pair from the outcome registry (task 35.3).
        CheckConstraint(check_sql(), name="ck_correspondence_games_result_termination"),
        one_of("correspondence_games", "draw_offer", COLORS),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    white_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    black_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    # Days for each move; NULL - no deadline (a simul board, moves at the players' own pace).
    days_per_move: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The simul this board belongs to; NULL - an ordinary correspondence game.
    simul_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("simuls.id", ondelete="CASCADE"), nullable=True,
                                                 index=True)
    # The main line in UCI separated by spaces and the position after it.
    moves: Mapped[str] = mapped_column(Text, default="", server_default="")
    fen: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), default="active", server_default="active", index=True)
    # When the side to move loses on time; NULL once the game is over. The scheduled task reads it by the index.
    turn_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    # The deadline the side to move was already reminded of (task 35.19): one reminder per deadline; a move sets a new
    # deadline, so the next one is reminded again.
    reminded_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The colour that offered a draw and waits for an answer; a move of the other side declines it.
    draw_offer: Mapped[str | None] = mapped_column(String(5), nullable=True)
    result: Mapped[str | None] = mapped_column(String(7), nullable=True)
    termination: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # The finished copy in games (the archive and the game review); NULL while the game is in progress.
    game_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("games.id", ondelete="SET NULL"), nullable=True,
                                                index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_move_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CorrespondenceVacation(Base):
    """
    A correspondence vacation (task 35.19): booked for whole days from starts_at; the days count against the calendar
    year (UTC) it starts in, correspondence_rules.VACATION_DAYS_PER_YEAR at most. While it lasts, the player's running
    deadlines are moved by its length and a new deadline starts when it ends (src/services/correspondence.py).
    """
    __tablename__ = "correspondence_vacations"
    __table_args__ = (CheckConstraint("days > 0", name="ck_correspondence_vacations_days"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    days: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
