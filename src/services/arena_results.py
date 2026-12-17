"""
The finished arena at a glance (task 33.7): each player's score line and berserk count, and the tournament summary.

Pure rules over the arena's finished games (src/services/arena.py reads them from arena_games in the order they were
paired):
- the score line of a player: the points of each of their games in turn (0, 1, 2, 4 on "fire", +1 for a berserk win),
  so the table shows how the score was made and where a streak ran, with a parallel line of "fire" marks (task 39.19:
  a doubled draw is 2 points, the same as a plain win, so the points alone cannot show it);
- berserks: how many of the player's games they started with berserk;
- the summary: players, their average rating, games, moves (half-moves recorded since 33.7), the share of white wins,
  black wins and draws, and the share of player-games played with berserk.
Shares are whole percent; with no finished games they are None. The client only shows these numbers.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from src.core.types import JsonObject
from src.models.game_outcome import FINISHED_RESULTS, GameResult, white_score

# Points of a game before "fire" doubling and the berserk bonus, by the player's result (src/services/arena.points).
BASE_POINTS = {1.0: 2, 0.5: 1, 0.0: 0}


@dataclass(frozen=True)
class PlayedGame:
    """A finished arena game as the summary needs it."""
    white_id: int
    black_id: int
    result: str
    white_points: int | None
    black_points: int | None
    white_berserk: bool
    black_berserk: bool
    plies: int | None

    @property
    def voided(self) -> bool:
        """
        A decisive game the table scored 0 for both sides - a repeated short arena game of a pair (arena.short_game_voided,
        P2-14): it moves no performance either, so resignations after 1.e4 e5 cannot win the first tie-break.
        """
        return self.result != GameResult.DRAW and self.white_points == 0 and self.black_points == 0


def _finished(games: Iterable[PlayedGame]) -> list[PlayedGame]:
    return [g for g in games if g.result in FINISHED_RESULTS]  # a game closed without a result ("*") does not count


def score_sheets(games: Iterable[PlayedGame]) -> dict[int, list[int]]:
    """Player id -> the points of each of their finished games, in the order played."""
    sheets: dict[int, list[int]] = {}
    for g in _finished(games):
        sheets.setdefault(g.white_id, []).append(g.white_points or 0)
        sheets.setdefault(g.black_id, []).append(g.black_points or 0)
    return sheets


def doubled(result_for_player: float, points: int | None) -> bool:
    """Whether a game's points were doubled by "fire": at least twice the base points of the result (a loss never is)."""
    base = BASE_POINTS[result_for_player]
    return base > 0 and (points or 0) >= 2 * base


def fire_sheets(games: Iterable[PlayedGame]) -> dict[int, list[bool]]:
    """Player id -> for each of their finished games (the order of score_sheets), whether its points were doubled."""
    marks: dict[int, list[bool]] = {}
    for g in _finished(games):
        white_result = white_score(g.result)
        marks.setdefault(g.white_id, []).append(doubled(white_result, g.white_points))
        marks.setdefault(g.black_id, []).append(doubled(1.0 - white_result, g.black_points))
    return marks


def berserks(games: Iterable[PlayedGame]) -> dict[int, int]:
    """Player id -> how many of their finished games they played with berserk."""
    counts: dict[int, int] = {}
    for g in _finished(games):
        counts[g.white_id] = counts.get(g.white_id, 0) + int(g.white_berserk)
        counts[g.black_id] = counts.get(g.black_id, 0) + int(g.black_berserk)
    return counts


def _percent(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def summary(games: Iterable[PlayedGame], ratings: list[int]) -> JsonObject:
    """The tournament's numbers for the results page."""
    done = _finished(games)
    total = len(done)
    return {
        "players": len(ratings),
        "average_rating": round(sum(ratings) / len(ratings)) if ratings else None,
        "games": total,
        "moves": sum(g.plies for g in done if g.plies is not None),
        "white_wins": _percent(sum(g.result == GameResult.WHITE_WINS for g in done), total),
        "black_wins": _percent(sum(g.result == GameResult.BLACK_WINS for g in done), total),
        "draws": _percent(sum(g.result == GameResult.DRAW for g in done), total),
        "berserk_rate": _percent(sum(int(g.white_berserk) + int(g.black_berserk) for g in done), 2 * total),
    }
