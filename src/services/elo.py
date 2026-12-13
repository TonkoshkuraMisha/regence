"""
The Elo rules of the site's three ratings in one place (task 46.7, R-7 of the consistency review of 09.12.2026).

The rated games of a time-control category (src/services/rating.py), the puzzle solver's rating (puzzles.py) and the
club ladder (ladder.py) all use the same logistic update - change = K x (result - expectation), never below a floor -
but with their own coefficients. Each system is a named record below; the modules take K, the provisional period and
the floor from it instead of keeping bare numbers. The values are exactly those the systems had before they moved here:
no rating changes. Pure: no database, no network.
"""

from dataclasses import dataclass

# 400 rating points mean 10 to 1 odds in the logistic Elo formula.
ELO_SCALE = 400


@dataclass(frozen=True)
class EloSystem:
    """The coefficients of one rating."""

    # K while fewer than provisional_games have been played: a "provisional" rating moves fast to its level.
    k_provisional: int
    # K after the provisional period.
    k_established: int
    provisional_games: int
    # The rating never falls below this; a loss at the floor takes only what is left above it.
    floor: int
    # FIDE's smaller K at the top: k_top while the current rating is at least top_rating. None - no such step.
    k_top: int | None = None
    top_rating: int | None = None

    def __post_init__(self) -> None:
        # A top step needs both its K and its rating: half of the pair would silently switch the step off.
        if (self.k_top is None) != (self.top_rating is None):
            raise ValueError("k_top and top_rating are set together")

    def k_factor(self, rating: int, games_played: int) -> int:
        """K for a player with this rating and this many games before the current one."""
        if games_played < self.provisional_games:
            return self.k_provisional
        if self.k_top is not None and self.top_rating is not None and rating >= self.top_rating:
            return self.k_top
        return self.k_established

    def bounded(self, rating: int) -> int:
        """The rating after a change, held at the floor."""
        return max(self.floor, rating)


def expected_score(rating: int, opponent: int) -> float:
    """The expected result (0..1) of a player with this rating against the opponent's rating."""
    return 1.0 / (1.0 + 10 ** ((opponent - rating) / ELO_SCALE))


# Rated games against people, per time-control category (task 17.8: provisional for the first 30 games).
GAMES = EloSystem(k_provisional=40, k_established=20, provisional_games=30, floor=100, k_top=10, top_rating=2400)
# The puzzle solver against the puzzle's rating.
PUZZLES = EloSystem(k_provisional=40, k_established=20, provisional_games=30, floor=400)
# The club ladder against a rung's bot.
LADDER = EloSystem(k_provisional=40, k_established=24, provisional_games=10, floor=100)
