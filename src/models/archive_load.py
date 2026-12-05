"""
The champions' archive load ledger: one row per champion whose own PGN file has been read into the database.

Why a ledger and not "the champion has games": a champion's games also arrive from the files of the other champions (a
Tal-Botvinnik game is in Tal's file too), so "has at least one game" used to stop Botvinnik's own file from ever being
read and left nine world champions with only their games against other champions. The row is written by
src/db/seed.ensure_champion_seeded after the file was read; while there is no row, the next visit of the champion's page
(or `python -m src.db.seed`) reads the file and adds the games that are not in the database yet.
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class ArchiveLoad(Base):
    """A champion whose own PGN file was read into the archive."""
    __tablename__ = "archive_loads"

    # The champion's file id from CHAMPIONS_META (src/db/seed.py), for example "Botvinnik".
    champion: Mapped[str] = mapped_column(String(32), primary_key=True)
    # The name of the file that was read (src/db/data/pgns or data/pgns).
    source_file: Mapped[str] = mapped_column(String(120))
    # How many games this read added; games already in the database (from other champions' files) are not counted.
    games_added: Mapped[int] = mapped_column(Integer)
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
