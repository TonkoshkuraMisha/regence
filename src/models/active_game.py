"""
One live game per player, enforced by the database (task 35.6; the engineering standard, section 5.7). A row exists
while the player is in a game between people that is in progress; user_id is the primary key, so a second live game
for the same player cannot be written - even if the Redis reservation (matchmaker._reserve_players) expired or Redis
lost its state. Rows are written in the transaction that creates the game (matchmaker._create_game_record) and removed
in the one that finishes or aborts it (game_state.finish_game, game_state._finalize_abort_in_db).
"""

from sqlalchemy import ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class ActiveGamePlayer(Base):
    """The player's live game; at most one per player (the primary key)."""
    __tablename__ = "active_game_players"

    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    game_id: Mapped[int] = mapped_column(Integer, ForeignKey("games.id", ondelete="CASCADE"), index=True)
