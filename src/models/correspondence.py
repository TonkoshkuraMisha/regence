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
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of

CORRESPONDENCE_STATUSES = ("active", "finished")
CHALLENGE_COLORS = ("white", "black", "random")
COLORS = ("white", "black")
CORRESPONDENCE_RESULTS = ("1-0", "0-1", "1/2-1/2")


class CorrespondenceChallenge(Base):
    """An offer of a correspondence game: to a player or open (to_id NULL); accepting it creates the game."""
    __tablename__ = "correspondence_challenges"
    __table_args__ = (one_of("correspondence_challenges", "color", CHALLENGE_COLORS),)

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
        one_of("correspondence_games", "draw_offer", COLORS),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    white_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    black_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    days_per_move: Mapped[int] = mapped_column(Integer)
    # The main line in UCI separated by spaces and the position after it.
    moves: Mapped[str] = mapped_column(Text, default="", server_default="")
    fen: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), default="active", server_default="active", index=True)
    # When the side to move loses on time; NULL once the game is over. The scheduled task reads it by the index.
    turn_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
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
