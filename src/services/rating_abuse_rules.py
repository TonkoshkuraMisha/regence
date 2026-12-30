"""
Pure rule of win trading (task 41.6): whether the rated games of one pair of players in the sweep's window look like
rating points poured from one account into the other. No database and no network: the sweep
(src/services/rating_abuse.py) reads the games and asks this module.

The rule (all of it, so a strong player who simply beats a friend often is not asked about): the pair met in at least
win_trading_min_games rated games; one player won at least win_trading_share of them (a draw counts as no win); the
winner's rating changes over those games add up to at least win_trading_min_points; and at least win_trading_short_share
of the games were shorter than win_trading_short_plies half-moves - points handed over by a resignation in the opening or
a flag lost on purpose, not won in a real game. The numbers are the AC_THRESHOLDS block (src/core/anticheat_thresholds.py),
not in git, so a pair cannot pace itself just under them. The verdict only asks a moderator; it never marks anyone.

Data: per game the two players, the winner (games.winner_id), the rating deltas the game applied (games.white_rating_delta,
games.black_rating_delta) and its number of half-moves (rows of the moves table).
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from src.core.anticheat_thresholds import AntiCheatThresholds

# The code a review request carries for the moderator: win_trading:<games>:<points>:<the other account's id>.
CONTEXT_PREFIX = "win_trading:"


@dataclass(frozen=True)
class PairGame:
    """One rated game of the pair, as the sweep read it."""

    white_id: int
    black_id: int
    winner_id: int | None
    white_delta: int | None
    black_delta: int | None
    plies: int

    def delta_of(self, player_id: int) -> int:
        """The rating change the game applied to this player (0 when none was recorded)."""
        delta = self.white_delta if player_id == self.white_id else self.black_delta
        return delta or 0


@dataclass(frozen=True)
class WinTrading:
    """A pair that matches the rule: who gained, from whom, over how many games and how many points."""

    beneficiary_id: int
    donor_id: int
    games: int
    wins: int
    points: int
    short_games: int

    def context(self) -> str:
        """The review request's context code for the moderator."""
        return f"{CONTEXT_PREFIX}{self.games}:{self.points}:{self.donor_id}"


def win_trading(games: Sequence[PairGame], thresholds: AntiCheatThresholds) -> WinTrading | None:
    """The verdict over all rated games of one pair in the window (see the module); None when it does not match."""
    if len(games) < thresholds.win_trading_min_games:
        return None
    wins = Counter(game.winner_id for game in games if game.winner_id is not None)
    if not wins:
        return None
    beneficiary_id, won = wins.most_common(1)[0]
    if won < thresholds.win_trading_share * len(games):
        return None
    first = games[0]
    donor_id = first.black_id if beneficiary_id == first.white_id else first.white_id
    points = sum(game.delta_of(beneficiary_id) for game in games)
    if points < thresholds.win_trading_min_points:
        return None
    short_games = sum(1 for game in games if game.plies < thresholds.win_trading_short_plies)
    if short_games < thresholds.win_trading_short_share * len(games):
        return None
    return WinTrading(beneficiary_id=beneficiary_id, donor_id=donor_id, games=len(games), wins=won, points=points,
                      short_games=short_games)
