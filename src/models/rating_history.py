"""
The rating ledger (task 35.4; the engineering standard, section 5.6): one row per rating change of a player - a rated
game finished (kind "game"), a compensation for a game lost to a player later marked as a cheater (kind
"compensation"), or a tournament game with bots lost without a game record (kind "forfeit", cold audit 16.12.2026,
item 5): a forfeit after confirming a restart or a withdrawal from the tournament changes the rating, but no row of games
exists for it, so the row names the tournament game (tournament_game_id) instead of a game. Exactly one of game_id and
tournament_game_id is set, and "forfeit" is the kind of the second (CHECK ck_rating_history_source). The current ratings in
users are derived from it and can be rebuilt and audited.

UNIQUE(game_id, user_id, kind) and UNIQUE(tournament_game_id, user_id, kind) make a second application of the same game
physically impossible - the database refuses it even if a code path forgot the status guard. Rows are written in the
same transaction that finishes the game (src/services/game_state.finish_game), applies the compensation
(src/services/rating_ledger.py) or records the forfeit (src/services/tournaments.py); they are never edited: a
correction is a new row.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of
from src.models.user import RATING_CATEGORIES

# What changed the rating: a rated game, a compensation for a game lost to a cheater, a tournament forfeit (no game row).
RATING_ENTRY_KINDS = ("game", "compensation", "forfeit")
# Exactly one source per row: a game, or for a forfeit the tournament game (task 39.89, the cold audit of 16.12.2026).
SOURCE_CHECK_SQL = ("(kind = 'forfeit' AND game_id IS NULL AND tournament_game_id IS NOT NULL)"
                    " OR (kind <> 'forfeit' AND game_id IS NOT NULL AND tournament_game_id IS NULL)")


class RatingHistory(Base):
    """A rating change of one player: the game it belongs to, the category, the rating before and after."""
    __tablename__ = "rating_history"
    __table_args__ = (
        UniqueConstraint("game_id", "user_id", "kind", name="uq_rating_history_game_user_kind"),
        one_of("rating_history", "kind", RATING_ENTRY_KINDS),
        one_of("rating_history", "category", RATING_CATEGORIES),
        CheckConstraint(SOURCE_CHECK_SQL, name="ck_rating_history_source"),
        Index("uq_rating_history_tgame_user_kind", "tournament_game_id", "user_id", "kind", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # RESTRICT, like games: accounts are anonymised, not deleted, so the history stays complete.
    game_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("games.id", ondelete="RESTRICT"), index=True,
                                                nullable=True)
    # A forfeit's tournament game (kind "forfeit" only); RESTRICT like game_id - the history stays complete.
    tournament_game_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tournament_games.id", ondelete="RESTRICT"), nullable=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(16))
    rating_before: Mapped[int] = mapped_column(Integer)
    rating_after: Mapped[int] = mapped_column(Integer)
    delta: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
