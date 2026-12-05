"""
Game outcome: the one registry of termination reasons and of the results each reason allows (task 35.3; the engineering
standard, appendix B). Pure data and rules, no database or network: the game models build their CHECK constraints from
it (games, correspondence_games), and every service that finishes a game validates the pair here before writing.

Why one registry: the reasons were free strings written by several modules - "agreement" in the database and
"draw_agreement" in events, python-chess names ("threefold_repetition", "fifty_moves") from simulations and Chess960, a
generic "draw" for fivefold repetition and the 75-move rule - so a decisive result with a draw reason could be stored.

The codes are the ones the client already renders (frontend i18n status.reasons.*). A reason may be NULL only for games
imported with a result but no recorded reason (the champions' archive, the library); a game played here always has one.
"""

from enum import StrEnum

import chess


class Termination(StrEnum):
    """Why a game ended. Values are stored in games.termination and sent to clients as event reasons."""

    CHECKMATE = "checkmate"
    RESIGNATION = "resignation"
    TIMEOUT = "timeout"
    ABANDONED = "abandoned"
    FAIR_PLAY = "fair_play"
    TIMEOUT_VS_INSUFFICIENT_MATERIAL = "timeout_vs_insufficient_material"
    ABANDONED_VS_INSUFFICIENT_MATERIAL = "abandoned_vs_insufficient_material"
    # The remaining player chose a draw when the opponent left (task 41.4).
    ABANDONED_DRAW = "abandoned_draw"
    STALEMATE = "stalemate"
    INSUFFICIENT_MATERIAL = "insufficient_material"
    DRAW_AGREEMENT = "draw_agreement"
    THREEFOLD_REPETITION = "repetition"
    FIVEFOLD_REPETITION = "fivefold_repetition"
    FIFTY_MOVE_RULE = "50_move_rule"
    SEVENTY_FIVE_MOVE_RULE = "75_move_rule"
    ADJUDICATION = "adjudication"
    ABORTED = "aborted"


class GameResult(StrEnum):
    """
    A game's result in PGN notation (task 35.16). Values are stored in games.result and sent to clients as they are; a
    StrEnum equals and hashes like its string, so a value read back from the database or Redis compares as the member.
    """

    WHITE_WINS = "1-0"
    BLACK_WINS = "0-1"
    DRAW = "1/2-1/2"
    UNFINISHED = "*"


DECISIVE = (GameResult.WHITE_WINS, GameResult.BLACK_WINS)
DRAW = (GameResult.DRAW,)
NO_RESULT = (GameResult.UNFINISHED,)
# Every finished result, and every result including "*" for a game without one: the value sets of the result columns
# (CHECK constraints next to the models) and of the services that accept a result.
FINISHED_RESULTS = DECISIVE + DRAW
ALL_RESULTS = FINISHED_RESULTS + NO_RESULT

# White's score in a finished game - the input of ratings, standings and self-play calibration: a win 1, a loss 0, and
# anything else (a draw, or "*" for a game without a result) a half, as every caller counted it before (task 35.16).
_WHITE_SCORE: dict[str, float] = {GameResult.WHITE_WINS: 1.0, GameResult.BLACK_WINS: 0.0}


def white_score(result: str | None) -> float:
    """White's points for a result (1, 0 or 0.5); Black's are 1 minus this."""
    return _WHITE_SCORE.get(result or "", 0.5)


# The allowed results of every reason (appendix B of the standard). Adjudication may give any result.
ALLOWED_RESULTS: dict[Termination, tuple[GameResult, ...]] = {
    Termination.CHECKMATE: DECISIVE,
    Termination.RESIGNATION: DECISIVE,
    Termination.TIMEOUT: DECISIVE,
    Termination.ABANDONED: DECISIVE,
    Termination.FAIR_PLAY: DECISIVE,
    Termination.TIMEOUT_VS_INSUFFICIENT_MATERIAL: DRAW,
    Termination.ABANDONED_VS_INSUFFICIENT_MATERIAL: DRAW,
    Termination.ABANDONED_DRAW: DRAW,
    Termination.STALEMATE: DRAW,
    Termination.INSUFFICIENT_MATERIAL: DRAW,
    Termination.DRAW_AGREEMENT: DRAW,
    Termination.THREEFOLD_REPETITION: DRAW,
    Termination.FIVEFOLD_REPETITION: DRAW,
    Termination.FIFTY_MOVE_RULE: DRAW,
    Termination.SEVENTY_FIVE_MOVE_RULE: DRAW,
    Termination.ADJUDICATION: DECISIVE + DRAW,
    Termination.ABORTED: NO_RESULT,
}

# The PGN standard's Termination tag (PGN specification 8.2/9.8.1) for every reason: exported games carry the standard
# word, our detailed code stays in games.termination (task 35.19). "normal" is any ending by the rules of chess.
PGN_TERMINATION: dict[Termination, str] = {
    Termination.CHECKMATE: "normal",
    Termination.RESIGNATION: "normal",
    Termination.TIMEOUT: "time forfeit",
    Termination.ABANDONED: "abandoned",
    Termination.FAIR_PLAY: "rules infraction",
    Termination.TIMEOUT_VS_INSUFFICIENT_MATERIAL: "time forfeit",
    Termination.ABANDONED_VS_INSUFFICIENT_MATERIAL: "abandoned",
    Termination.ABANDONED_DRAW: "abandoned",
    Termination.STALEMATE: "normal",
    Termination.INSUFFICIENT_MATERIAL: "normal",
    Termination.DRAW_AGREEMENT: "normal",
    Termination.THREEFOLD_REPETITION: "normal",
    Termination.FIVEFOLD_REPETITION: "normal",
    Termination.FIFTY_MOVE_RULE: "normal",
    Termination.SEVENTY_FIVE_MOVE_RULE: "normal",
    Termination.ADJUDICATION: "adjudication",
    Termination.ABORTED: "unterminated",
}

# Old spellings found in stored rows and in older clients, mapped to the registry (the migration rewrites the rows; the
# bot-game API still accepts "agreement" from clients that predate 01.12.2026).
LEGACY_ALIASES: dict[str, Termination] = {
    "agreement": Termination.DRAW_AGREEMENT,
    "normal": Termination.ADJUDICATION,
    "threefold_repetition": Termination.THREEFOLD_REPETITION,
    "fifty_moves": Termination.FIFTY_MOVE_RULE,
    "seventyfive_moves": Termination.SEVENTY_FIVE_MOVE_RULE,
}

# python-chess Outcome.termination -> our reason.
_CHESS_TERMINATIONS: dict[chess.Termination, Termination] = {
    chess.Termination.CHECKMATE: Termination.CHECKMATE,
    chess.Termination.STALEMATE: Termination.STALEMATE,
    chess.Termination.INSUFFICIENT_MATERIAL: Termination.INSUFFICIENT_MATERIAL,
    chess.Termination.SEVENTYFIVE_MOVES: Termination.SEVENTY_FIVE_MOVE_RULE,
    chess.Termination.FIVEFOLD_REPETITION: Termination.FIVEFOLD_REPETITION,
    chess.Termination.FIFTY_MOVES: Termination.FIFTY_MOVE_RULE,
    chess.Termination.THREEFOLD_REPETITION: Termination.THREEFOLD_REPETITION,
}


class InvalidOutcome(ValueError):
    """A (result, termination) pair outside the registry - a programming error, never written."""


def normalize(code: str) -> Termination:
    """A stored or client code (possibly a legacy spelling) as a registry reason; InvalidOutcome if unknown."""
    if code in LEGACY_ALIASES:
        return LEGACY_ALIASES[code]
    try:
        return Termination(code)
    except ValueError as exc:
        raise InvalidOutcome(f"unknown termination {code!r}") from exc


def from_chess(termination: chess.Termination) -> Termination:
    """The reason of a python-chess Outcome (variant terminations are not played here)."""
    try:
        return _CHESS_TERMINATIONS[termination]
    except KeyError as exc:
        raise InvalidOutcome(f"unsupported python-chess termination {termination!r}") from exc


def validate(result: str, termination: str) -> Termination:
    """
    The checked reason of a finished game: the code must be in the registry and the result one it allows. Raises
    InvalidOutcome otherwise. Called by every service right before it writes a finished game.
    """
    reason = normalize(termination)
    if result not in ALLOWED_RESULTS[reason]:
        raise InvalidOutcome(f"result {str(result)!r} is not allowed for termination {reason.value!r}")
    return reason


def check_sql(result_column: str = "result", termination_column: str = "termination") -> str:
    """
    The SQL of the CHECK constraint that mirrors ALLOWED_RESULTS: a NULL reason (an imported game, or a game in
    progress) is allowed with any result; otherwise the result must be one the reason allows.
    """
    clauses = [f"{termination_column} IS NULL"]
    for reason, results in ALLOWED_RESULTS.items():
        allowed = ", ".join(f"'{r}'" for r in results)
        clauses.append(f"({termination_column} = '{reason.value}' AND {result_column} IN ({allowed}))")
    return " OR ".join(clauses)
