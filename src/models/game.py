# --- FILE: src/models/game.py ---
"""
A game (the games table) - shared by all kinds of play: with a human, with a bot, the masters archive, a tournament simulation.

Who writes: the start of a game with a human - src/services/matchmaker.py; moves and clocks during play and the result -
src/services/game_state.py (the source of truth during a game is Redis, the state is copied here); a game with a bot
in full after it ends - src/api/bots.py (save-game); the archive - src/db/seed.py; bot-vs-bot games -
src/services/tournament_simulation.py (is_simulation).

Main fields: pgn - the move record; board_fen, turn, clocks and state_version - the state of a game in progress (it is restored
from them if it vanished from Redis), hourglass, odds_kind and odds_giver - the odds, kept so a rematch after the end gives
them again (task 52.1); result and termination - the result and its reason; players' ratings at the start
and the change after the game; analysis_json - the saved engine review; positions_indexed - the game is already laid out into
the position index; client_save_id - the client's id of a bot game save, unique, so a repeated save gets the game
already written (task 41.44).
"""

import enum
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.public_ids import new_public_id
from src.models.base import Base, one_of
from src.models.game_outcome import ALL_RESULTS, check_sql

# The game result (CHECK ck_games_result; the same set - game_engine.GAME_RESULTS, checked by tests/test_db_integrity.py).
# NULL - the game has not finished yet.
GAME_RESULTS = ALL_RESULTS
# Whose move it is in a game in progress (CHECK ck_games_turn, task 42.17).
TURNS = ("w", "b")
# The status and the outcome agree (CHECK ck_games_status_outcome, task 42.17): a COMPLETED game has a result and was not
# ended as "aborted"; an ABORTED game has no result or "*" and no reason but "aborted". A game in progress is not limited:
# the finish writes the result before the status with a query in between (game_state._record_finish autoflushes after
# setting the result), and the abort writes the status before the result - both pass through these half states in one
# transaction. An imported game whose source has no result keeps "*" as COMPLETED with no reason (src/db/seed.py).
STATUS_OUTCOME_SQL = (
    "(status <> 'COMPLETED' OR (result IS NOT NULL AND (termination IS NULL OR termination <> 'aborted')))"
    " AND (status <> 'ABORTED' OR ((result IS NULL OR result = '*') AND (termination IS NULL OR termination = 'aborted')))"
)


class GameStatus(str, enum.Enum):
    """
    The game status: PENDING - the default value (a game between people is created straight as IN_PROGRESS);
    IN_PROGRESS - in progress; COMPLETED - finished with a result; ABORTED - cancelled while fewer than two
    plies were made (by a player or because of a no-show on the first move), the rating does not change. ABORTED is also given
    to the stub record
    of a Swiss round when the game could not be started (src/services/arena.py, _score_unplayed).
    """
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"


class Game(Base):
    """One game of any kind. What is in which fields and who writes them - in the module description above."""
    __tablename__ = "games"
    # The (result, termination) pair must be one the outcome registry allows (task 35.3, src/models/game_outcome.py).
    __table_args__ = (
        one_of("games", "result", GAME_RESULTS),
        CheckConstraint(check_sql(), name="ck_games_result_termination"),
        CheckConstraint(STATUS_OUTCOME_SQL, name="ck_games_status_outcome"),
        one_of("games", "turn", TURNS),
        # A player's archive and statistics: games of one side, newest first (profile._archive_conditions) - the
        # planner walks these instead of sorting every game of the player (review 03.12.2026).
        Index("ix_games_white_finished", "white_player_id", "finished_at"),
        Index("ix_games_black_finished", "black_player_id", "finished_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The random short id of the game's public link (task 35.14b, src/core/public_ids.py); set for every new game,
    # NULL for games from before it (their numeric links keep working).
    public_id: Mapped[str | None] = mapped_column(String(12), unique=True, index=True, nullable=True,
                                                  default=new_public_id)
    # The client's id of one save of a bot game (task 41.44, POST /bots/save-game): a repeat of a save whose answer was lost
    # meets the unique key and gets the game already written instead of a second one. NULL - games of other kinds and
    # saves from clients before 41.44.
    client_save_id: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    # RESTRICT is a deliberate decision (database audit 29.1, finding 5): a player with games is not deleted, the account
    # is anonymised (src/services/account.py), and the games stay with the opponent and in statistics. The same for winner_id
    # and moves.
    white_player_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
                                                 index=True)
    black_player_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
                                                 index=True)

    pgn: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[GameStatus] = mapped_column(
        Enum(GameStatus, name="gamestatus"),
        default=GameStatus.PENDING,
        nullable=False,
        index=True,
    )

    base_time_ms: Mapped[int] = mapped_column(Integer, default=180000, server_default="180000", nullable=False)
    increment_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    is_rated: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    # "Hourglass" (handicap, 21.1): the time spent by the mover is added to the opponent (src/services/game_state.py).
    hourglass: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # Odds with a giver (material, time, tempo - src/services/odds.py) and who gives them ("white" / "black"); None - no
    # such odds. Kept here, not only in Redis, so a rematch accepted after the end gives the same odds (re-audit 12.12).
    odds_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    odds_giver: Mapped[str | None] = mapped_column(String(5), nullable=True)

    state_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    turn: Mapped[str] = mapped_column(String(1), default="w", server_default="w", nullable=False)
    # The initial position of a game between people that did not start from the standard setup: a handicap (21.1) or Fischer
    # chess;
    # None - the standard setup. A game with a bot has its own position recorded in the SetUp/FEN headers of its PGN.
    initial_fen: Mapped[str | None] = mapped_column(String(100), nullable=True)
    board_fen: Mapped[str] = mapped_column(
        String,
        default="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        server_default="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        nullable=False,
    )

    # Clocks: the remaining time of the sides at the moment of the last move and the time of that move by the server clock
    # (milliseconds
    # of the Unix epoch). The remainder of the side that is thinking now = its value minus the time elapsed since last_move_at.
    white_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    black_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_move_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    result: Mapped[str | None] = mapped_column(String(10), nullable=True)
    termination: Mapped[str | None] = mapped_column(String(50), nullable=True)
    winner_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True,
                                                  index=True)

    # Players' ratings in the game's category at its start and the change after it - the rating history is built from them
    # (GET /profile/{username}/rating-history). For a casual and a cancelled game between people the change is 0;
    # for archive games and games with bots outside tournaments the change fields are empty.
    white_initial_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    black_initial_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    white_rating_delta: Mapped[int | None] = mapped_column(Integer, nullable=True)
    black_rating_delta: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # The date ("YYYY.MM.DD", as in PGN), place and opening code: for archive games - from the PGN headers, for those played on
    # the
    # site - the end date, the site name and the code from the openings table (src/services/openings.py).
    pgn_date: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    site: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    eco: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)

    analysis_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A summary of move telemetry per side (src/services/anticheat.telemetry_summary): rhythm, focus loss, premoves,
    # penalty. Written when the game is evaluated by anti-cheat or before the raw moves are deleted from moves after
    # RETENTION_DAYS
    # (src/services/telemetry_retention.py) - after that the game's moves remain only here.
    telemetry_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # When anti-cheat evaluated the game's telemetry (src/services/anticheat.evaluate_game_telemetry): set by the
    # evaluation's own commit, so a game is never penalised twice and a failed evaluation leaves it unmarked (task
    # 39.212 d). Null - not evaluated (or evaluated before the mark lived here: such a game has its telemetry_summary,
    # by which the hourly retry sweep, anticheat.evaluate_missed, tells it apart - task 39.230).
    telemetry_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The engine match of the game's review (task 58.1, src/services/engine_match.evaluate_game): per side the counted
    # positions, first-line matches and their share, by phase and time band. Written once, by a conditional update that
    # is also the "evaluated" mark; null - not evaluated (not a rated game of two people, the background review has not
    # reached it, a review that did not replay or a failed evaluation). none_as_null: Python None is SQL NULL, never the
    # JSON text 'null' that the conditional update's IS NULL would not see.
    engine_match: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # The name of a personality from the opponent workshop: in the database the opponent is a shared bot user,
    # while the archive and PGN show the name the player gave it.
    personality_name: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # A bot-vs-bot game played by the server in a tournament (task 15.2): without a rating, not in the archive and the profile
    # statistics, opened by a link from the tournament.
    is_simulation: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # The game is laid out into the position index (task 16.1, src/services/position_index.py) - it is not computed again.
    positions_indexed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # A training game (rule 2 of Part II): the player used the mentor - advice or move checking.
    # Without a rating (games with bots are unrated anyway), marked in the archive.
    assisted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # Blindfold play (task 19.5): tier 1-4 (own pieces visible -> vanish -> pawns only -> completely) and the number
    # of peeks; null - an ordinary game. Only unrated games.
    blindfold_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    blindfold_peeks: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    # lazy="raise" (task 35.16, standard: no implicit lazy loading): under asyncio an implicit load is a hidden query in
    # the middle of a request; a code path that needs a player or the moves loads them explicitly (selectinload) or
    # queries them. tests/test_no_lazy_loading.py holds every relationship to this.
    white_player = relationship("User", foreign_keys=[white_player_id], lazy="raise")
    black_player = relationship("User", foreign_keys=[black_player_id], lazy="raise")
    moves = relationship("Move", cascade="all, delete-orphan", lazy="raise")
