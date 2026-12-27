"""
Elo rating and time-control categories.

A game's category is by the estimate of its duration "base + 40 x increment": under 3 minutes - bullet, under 8 - blitz,
under 25 - rapid, otherwise classical (classify_time_control). A player has a separate rating and game counter in each
category (users.*_rating, users.*_games_played).

Recalculation after a game (FideEloSystem.calculate_new_ratings): the expected result from the rating difference, the change
= K x (result - expectation). K = 40 for the first PROVISIONAL_GAMES games in a category ("provisional" rating), then 20,
from 2400 - 10. The rating does not fall below 100. Called when a rated game finishes
(src/services/game_state.finish_game); the change is saved in games.*_rating_delta.

A live game between people is rated only when its players asked for it and neither carries the fair-play flag
(rated_game, task 39.83, owner decision 15.12.2026): a flagged player still plays in the lobby, but those games never move
anyone's rating. It is applied to every game the matchmaker creates (lobby, links, rematches, arena rounds); tournament
games against the site's bots keep their own rule (src/api/bots.py).

K is different for each player, so the changes of the two sides need not be equal in size. K, the provisional period and
the floor are the GAMES system of src/services/elo.py, next to the puzzle and ladder ratings' own (task 46.7).

Before a rated game the lobby shows what it would change: rating_stakes gives a player's change for a win, a draw and
a loss by the same calculate_new_ratings the finished game applies, so the preview and the change are one rule
(task 53.13; the lobby rows - matchmaker.add_lobby_stakes).
"""

from src.models.game_outcome import GameResult
from src.models.user import RATING_CATEGORIES, RatingCategory, User
from src.services.elo import GAMES, expected_score

# The results a stake is given for, from the player's side (taken as White): their win, a draw, their loss (task 53.13).
_STAKE_RESULTS = {"win": GameResult.WHITE_WINS, "draw": GameResult.DRAW, "loss": GameResult.BLACK_WINS}


def rating_stakes(rating: int, games_played: int, opponent_rating: int) -> dict[str, int]:
    """
    What a rated game would change the player's rating by for a win, a draw and a loss (task 53.13): the change
    FideEloSystem.calculate_new_ratings returns for the player taken as White - Elo does not depend on the colour, and
    the floor already bounds a loss. games_played is the player's count in the game's category (their K-factor); the
    opponent's count moves only the opponent's change, so it is not needed.
    """
    return {name: FideEloSystem.calculate_new_ratings(rating, opponent_rating, result, white_games=games_played)[1]
            for name, result in _STAKE_RESULTS.items()}


def rated_game(asked: bool, *players: User) -> bool:
    """
    Whether a live game is rated: asked for it and no player carries the fair-play flag (is_cheater; owner decision
    15.12.2026, option "c" of task 39.83). Checked where the game is created and where a lobby challenge or a link is
    published, so the opponent sees "casual" before the start.
    """
    return asked and not any(player.is_cheater for player in players)


# Category by the estimate of a game's duration (base + 40 moves for the per-move increment) - the same
# heuristic that lichess.org uses to separate bullet/blitz/rapid/classical.
# Each constant is the lower bound of the named category in seconds: from 3 minutes - blitz, from 8 - rapid, from 25 -
# classical; under 3 minutes - bullet.
_BLITZ_THRESHOLD_S = 180
_RAPID_THRESHOLD_S = 480
_CLASSICAL_THRESHOLD_S = 1500
# How many moves are built into the game duration estimate.
ESTIMATED_MOVES = 40
# No rating falls below this (a new account starts above it); the returned delta is the change actually applied.
RATING_FLOOR = GAMES.floor
# For the first games in a category the rating is provisional: K = 40 and a mark in the interface (task 17.8).
PROVISIONAL_GAMES = GAMES.provisional_games


def provisional_categories(user: User) -> list[str]:
    """
    The categories whose rating is still provisional: fewer than PROVISIONAL_GAMES rated games. One rule for one's own
    profile and anyone's (task 46.6: the "?" mark wherever the rating is shown).
    """
    return [c for c in RATING_CATEGORIES if is_provisional(user, c)]


def is_provisional(user: User, category: RatingCategory) -> bool:
    """
    Whether the player's rating in this category is still provisional (provisional_after). A bot's rating is set by its
    strength, not earned in rated games, so it is never provisional: a house bot would otherwise carry "?" for ever
    (review of 17.12).
    """
    return not user.is_bot and provisional_after(user.games_played_for(category))


def provisional_after(games_played: int | None) -> bool:
    """
    The provisional rule on a game count: fewer than PROVISIONAL_GAMES rated games in the category. A count not yet set
    (a user row not flushed, where the column default has not applied) means no games.
    """
    return (games_played or 0) < PROVISIONAL_GAMES


def classify_time_control(base_time_ms: int, increment_ms: int) -> RatingCategory:
    """
    Time-control category by the estimate of the game's duration (the boundaries are in the module description). Whole
    milliseconds, no float seconds (audit 39.85): a duration exactly on a boundary is classed the same way as
    category_duration_bounds_ms selects it in SQL.
    """
    estimated_ms = base_time_ms + ESTIMATED_MOVES * increment_ms
    if estimated_ms < _BLITZ_THRESHOLD_S * 1000:
        return "bullet"
    if estimated_ms < _RAPID_THRESHOLD_S * 1000:
        return "blitz"
    if estimated_ms < _CLASSICAL_THRESHOLD_S * 1000:
        return "rapid"
    return "classical"


def category_duration_bounds_ms(category: RatingCategory) -> tuple[int | None, int | None]:
    """
    Category bounds [lower, upper) by the duration estimate base_time_ms + 40 * increment_ms.
    Needed to select a category's games in SQL by the same rule as classify_time_control.
    """
    thresholds_ms = [_BLITZ_THRESHOLD_S * 1000, _RAPID_THRESHOLD_S * 1000, _CLASSICAL_THRESHOLD_S * 1000]
    lower = [None, *thresholds_ms]
    upper = [*thresholds_ms, None]
    index = ("bullet", "blitz", "rapid", "classical").index(category)
    return lower[index], upper[index]


class FideEloSystem:
    """
    Rating calculation system according to FIDE standards.
    Includes a dynamic K-factor depending on the current rating and experience.

    Simplifications compared with the FIDE rules: K = 10 applies while the current rating is not below 2400 (not forever
    after reaching it); there is no special K for young players; recalculation is after every game.
    """

    @staticmethod
    def get_k_factor(rating: int, games_played: int = PROVISIONAL_GAMES) -> int:
        """
        K-factor: 40 - while fewer than PROVISIONAL_GAMES games have been played in the category (at any rating), then 10 at
        a rating from 2400 and 20 otherwise. games_played is the number of games before this game.
        """
        return GAMES.k_factor(rating, games_played)

    @staticmethod
    def expected_score(rating_a: int, rating_b: int) -> float:
        """Expected result of player A against B (from 0 to 1) by the logistic Elo formula: 400 points - 10 to 1."""
        return expected_score(rating_a, rating_b)

    @classmethod
    def calculate_new_ratings(
        cls,
        white_rating: int,
        black_rating: int,
        result: str,
        white_games: int = 30,
        black_games: int = 30
    ) -> tuple[int, int, int, int]:
        """
        Returns: (new_white_rating, white_delta, new_black_rating, black_delta)

        result - "1-0", "0-1", "1/2-1/2" or the codes white_won_on_time, black_won_on_time, draw_agreement; any other
        value is a ValueError. white_games and black_games are the player's number of games in the category before this
        game (by default 30, i.e. the rating is no longer provisional). The delta returned is the actual change: when the
        rating stops at the lower bound of 100 it is smaller than the formula's, so the rating ledger's rating_after
        always equals the stored rating and a cheater's victim is refunded exactly what they lost (review 2, C-07).
        """
        if result in (GameResult.WHITE_WINS, "white_won_on_time"):
            score_white, score_black = 1.0, 0.0
        elif result in (GameResult.BLACK_WINS, "black_won_on_time"):
            score_white, score_black = 0.0, 1.0
        elif result in (GameResult.DRAW, "draw_agreement"):
            score_white, score_black = 0.5, 0.5
        else:
            raise ValueError(f"Unknown game result: {result}")

        expected_white = cls.expected_score(white_rating, black_rating)
        expected_black = cls.expected_score(black_rating, white_rating)

        k_white = cls.get_k_factor(white_rating, white_games)
        k_black = cls.get_k_factor(black_rating, black_games)

        delta_white = round(k_white * (score_white - expected_white))
        delta_black = round(k_black * (score_black - expected_black))

        # The rating stops at the floor (GAMES.floor); the delta returned is the change actually made.
        new_white = GAMES.bounded(white_rating + delta_white)
        new_black = GAMES.bounded(black_rating + delta_black)

        return new_white, new_white - white_rating, new_black, new_black - black_rating


elo_calculator = FideEloSystem()
