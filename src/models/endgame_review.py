# --- FILE: src/models/endgame_review.py ---
"""
The review schedule of the endgame trainer (task 53.2): when a position the player has played comes back. The positions
are client data (frontend/src/content/endgames.json), so a row holds only the exercise id and where it stands in the
schedule. The rules of the schedule are src/services/endgame_review_rules.py; the reads and writes are
src/services/endgame_reviews.py.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class EndgameReview(Base):
    """
    One endgame trainer exercise in a player's review schedule: its place in the intervals
    (endgame_review_rules.INTERVALS_DAYS) and the moment it is due again. One row per "player - exercise" pair, made by
    the player's first finished attempt at it. The unique key also serves the lookups by player.
    """
    __tablename__ = "endgame_reviews"
    __table_args__ = (UniqueConstraint("user_id", "exercise_id", name="uq_endgame_reviews_user_exercise"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # The id of the exercise in content/endgames.json (kq_center, lucena, ...).
    exercise_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # The place in INTERVALS_DAYS of the interval that set due_at.
    interval_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )
