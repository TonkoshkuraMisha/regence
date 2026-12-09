"""
Kinds of rows in the users table (task 29.2, database audit 29.1, finding 2): one place for the rules "who is a real
player", "who keeps a place in a table" and "who enters a ranking" (task 46.1) and "is this a game of the masters'
archive".

The users table holds three kinds of rows. Live accounts log in by password. Historical bots are playable opponents,
created by src/api/bots.py. Archive players are the masters of the past and their opponents from PGN, created by
src/db/seed.py: they have games to view but are never played. Bots and archive players both have is_bot; an archive
player also has is_archive (a CHECK keeps is_archive only on is_bot rows). Neither of them can log in: instead of a
password hash they carry a marker that is not a bcrypt hash.

Before, the archive was recognised by comparing the password field with its marker, and that string was copied into
three modules. Now the marker is only written (by the seed) and the flag is read. The archive stays in users rather than
in a separate table (the choice of task 29.2, reasons in docs/RESEARCH.md): archive games are ordinary
games rows with two player references, and the viewer, the opening explorer and the "Watch" page read them like any
other game.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement
from sqlalchemy.orm.util import AliasedClass

from src.models.user import User
from src.services import account_state

# Written instead of a password hash for archive players (src/db/seed.py): not a bcrypt hash, so nobody logs in as them.
ARCHIVE_PASSWORD_MARKER = "!historical_archive_no_login!"
# The rating of an archive opponent without one of their own (most historical games have no real ratings).
ARCHIVE_DEFAULT_RATING = 2450


def archive_player(username: str, rating: int = ARCHIVE_DEFAULT_RATING) -> User:
    """
    A new archive player row: the name from the PGN headers, no login, one fixed historical rating in every category
    (archive games are never rated or replayed).
    """
    return User(username=username, hashed_password=ARCHIVE_PASSWORD_MARKER, bullet_rating=rating, blitz_rating=rating,
                rapid_rating=rating, classical_rating=rating, is_cheater=False, trust_factor=100, is_bot=True,
                is_archive=True)


def real_players() -> tuple[ColumnElement[bool], ...]:
    """SQL conditions of a live player: not a bot or an archive player, and an open account (search, profiles, social)."""
    return User.is_bot.is_(False), *account_state.open_account()


def standing_players() -> tuple[ColumnElement[bool], ...]:
    """
    SQL conditions of a player who keeps a place in a competition table - arena places, conference tables, the Cup (task
    46.1): an open account without the cheater flag. House bots keep theirs: they play in arenas (task 41.36). The one
    rule for every such table; a table that ranks people only uses ranked_players. A child is not excluded here - kid
    mode masks the row (task 44.5).
    """
    return *account_state.open_account(), User.is_cheater.is_(False)


def ranked_players() -> tuple[ColumnElement[bool], ...]:
    """
    SQL conditions of a player who enters a ranking of people (the rating leaderboard, the season league, puzzle tables,
    the legends week): standing_players and not a bot or an archive player.
    """
    return User.is_bot.is_(False), *standing_players()


def archive_game(white: type[User] | AliasedClass[User], black: type[User] | AliasedClass[User],
                 ) -> tuple[ColumnElement[bool], ...]:
    """SQL conditions of a masters' archive game: both players (aliases of User joined to the game) are archive players."""
    return white.is_archive.is_(True), black.is_archive.is_(True)
