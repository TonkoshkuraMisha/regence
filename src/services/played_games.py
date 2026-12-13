"""
What counts as a player's played game (task 46.7, R-9 of the consistency review of 09.12.2026).

The profile's totals, the activity calendar, achievements, the weekly summary, the club table and a coach's view of a
pupil each counted "games played" by their own filter. One definition now: a game the player sat at that ended
(games.status COMPLETED) and is not a tournament's bot-against-bot simulation (games.is_simulation). Each place adds only
what is its own and named as such: the profile's archive needs a move record to show (profile._archive_conditions),
the league counts rated games ("rated games"), an arena counts its own games including no-shows (arena_players.games).
Pure query pieces over the games table, no session.
"""

from sqlalchemy import ColumnElement, and_, or_

from src.models.game import Game, GameStatus


def played_by(user_id: int) -> ColumnElement[bool]:
    """The player sat at the game, with either colour."""
    return or_(Game.white_player_id == user_id, Game.black_player_id == user_id)


def finished() -> ColumnElement[bool]:
    """A game that ended and was played at the board, not simulated."""
    return and_(Game.status == GameStatus.COMPLETED, Game.is_simulation.is_(False))


def finished_games(user_id: int) -> list[ColumnElement[bool]]:
    """The conditions of the player's played games, for a WHERE."""
    return [played_by(user_id), finished()]
