"""
The personal score between a player and other players (task 44.13, owner's look of 27.12.2026: the Friends page shows
one's score against each player one follows).

A game counts when both sat at it and it was played to the end (played_games.finished: games.status COMPLETED, not a
tournament's bot-against-bot simulation), rated or casual, any time control - the whole history between the two, as a
crosstable counts it. Its side comes from the colour and games.result (1-0, 0-1, 1/2-1/2); a finished game without a
result is not counted. One grouped query over the games table (indexes ix_games_white_finished /
ix_games_black_finished lead with the player's id); the folding of its rows is a pure function, tested alone.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.game import Game
from src.models.game_outcome import GameResult
from src.services.played_games import finished


@dataclass(frozen=True)
class Score:
    """One player's results against one opponent."""

    wins: int = 0
    draws: int = 0
    losses: int = 0

    def as_json(self) -> dict[str, int]:
        return {"wins": self.wins, "draws": self.draws, "losses": self.losses}


def fold(player_id: int, rows: Iterable[tuple[int, int, str | None, int]]) -> dict[int, Score]:
    """
    Rows (white id, black id, result, games) of games between the player and others -> the player's score against each
    opponent. A row where the player sat at neither side, or with no decisive or drawn result, adds nothing.
    """
    tally: dict[int, list[int]] = {}
    for white_id, black_id, result, games in rows:
        if player_id not in (white_id, black_id) or white_id == black_id:
            continue
        opponent = black_id if white_id == player_id else white_id
        if result == GameResult.DRAW:
            column = 1
        elif result in (GameResult.WHITE_WINS, GameResult.BLACK_WINS):
            won = (result == GameResult.WHITE_WINS) == (white_id == player_id)
            column = 0 if won else 2
        else:
            continue
        tally.setdefault(opponent, [0, 0, 0])[column] += games
    return {opponent: Score(*counts) for opponent, counts in tally.items()}


async def scores(db: AsyncSession, player_id: int, opponent_ids: Collection[int]) -> dict[int, Score]:
    """The player's score against each of the opponents; an opponent never met is missing (read it as Score())."""
    if not opponent_ids:
        return {}
    rows = (await db.execute(
        select(Game.white_player_id, Game.black_player_id, Game.result, func.count())
        .where(finished(), or_(and_(Game.white_player_id == player_id, Game.black_player_id.in_(opponent_ids)),
                               and_(Game.black_player_id == player_id, Game.white_player_id.in_(opponent_ids))))
        .group_by(Game.white_player_id, Game.black_player_id, Game.result)
    )).tuples().all()
    return fold(player_id, rows)
