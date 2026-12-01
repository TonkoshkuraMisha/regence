"""
The rating ledger (task 35.4; the engineering standard, section 5.6): one row per rating change of a player - a rated
game finished (kind "game") or a compensation for a game lost to a player later marked as a cheater
(kind "compensation"). The current ratings in users are derived from it and can be rebuilt and audited.

UNIQUE(game_id, user_id, kind) makes a second application of the same game physically impossible - the database refuses
it even if a code path forgot the status guard. Rows are written in the same transaction that finishes the game
(src/services/game_state.finish_game) or applies the compensation (src/services/rating_ledger.py); they are never
edited: a correction is a new row.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, one_of
from src.models.user import RATING_CATEGORIES

# What changed the rating: a rated game, or a compensation for a game lost to a cheater.
RATING_ENTRY_KINDS = ("game", "compensation")


class RatingHistory(Base):
    """A rating change of one player: the game it belongs to, the category, the rating before and after."""
    __tablename__ = "rating_history"
    __table_args__ = (
        UniqueConstraint("game_id", "user_id", "kind", name="uq_rating_history_game_user_kind"),
        one_of("rating_history", "kind", RATING_ENTRY_KINDS),
        one_of("rating_history", "category", RATING_CATEGORIES),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # RESTRICT, like games: accounts are anonymised, not deleted, so the history stays complete.
    game_id: Mapped[int] = mapped_column(Integer, ForeignKey("games.id", ondelete="RESTRICT"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(16))
    rating_before: Mapped[int] = mapped_column(Integer)
    rating_after: Mapped[int] = mapped_column(Integer)
    delta: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
