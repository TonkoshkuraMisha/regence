"""
The computer side of the endgame trainers at a chosen strength (owner request 19.12.2026, task 48.26): picks the reply
from the tablebase answer's move list (src/services/tablebase.py), so a weaker opponent costs no engine time.

The rules, pure (no network, no database; the random source is passed in, so a test fixes it):
- The moves are split by what they leave the mover: win, likely win, draw, likely loss or loss (the tablebase gives each
  move's category for the opponent; with the 50-move rule ignored a "cursed" win counts as a win and a "blessed" loss as a
  loss; "maybe-win" / "maybe-loss" - the engine fallback between a draw and a win, or the tablebase unsure of the 50-move
  rule - rank between the draw and the sure result, task 39.106). Only the moves of the best outcome the mover still has
  are candidates: a weaker opponent plays worse, never into a worse result. In the
  trainers that means the defender of a lost position chooses among its losing moves, and the attacker of a drawn one
  never gives the game away.
- The best candidate: for a loss - the longest resistance (the largest distance to mate, else to the zeroing move); for a
  win - the fastest; for a draw - the move that leaves the opponent the fewest legal replies (the most pressure, so a
  defender has the most chances to go wrong), ties in the tablebase's own order.
- LEVELS: with that probability the best candidate is played, otherwise a uniformly random other candidate. "perfect"
  always plays the best one - the trainer's former behaviour.
"""

import random
from collections.abc import Sequence
from typing import Literal

import chess

from src.core.types import JsonObject

Level = Literal["novice", "club", "strong", "perfect"]

# Level -> the probability of playing the best candidate (the rest of the time a random other candidate of the same
# outcome). The order is the order of the client's level picker (frontend/src/services/tablebase.ts, OPPONENT_LEVELS).
LEVELS: dict[str, float] = {"novice": 0.2, "club": 0.5, "strong": 0.8, "perfect": 1.0}

# A move's category (for the opponent, as the tablebase gives it) -> the rank of the result it leaves the mover: 2 win,
# 1 likely win, 0 draw, -1 likely loss, -2 loss. Only the sign matters to _best (a win - the fastest, a loss - the longest).
# The maybe-* categories used to be missing, so those moves were dropped as unknown (task 39.106).
WIN_RANK = 2
LIKELY_RANK = 1
_MOVER_RESULT: dict[str, int] = {
    "loss": WIN_RANK,
    "maybe-loss": LIKELY_RANK,
    "draw": 0,
    "maybe-win": -LIKELY_RANK,
    "win": -WIN_RANK,
}
# The 50-move rule's own categories: with the rule ignored they are the plain win and loss; with it, a draw.
_FIFTY_IGNORED: dict[str, int] = {"blessed-loss": WIN_RANK, "cursed-win": -WIN_RANK}
_FIFTY_KEPT: dict[str, int] = {"blessed-loss": 0, "cursed-win": 0}


def plain_category(category: str | None, ignore_fifty: bool) -> str | None:
    """A position's category with the 50-move rule ignored: cursed-win is a win, blessed-loss a loss; others as they are."""
    if ignore_fifty and category in ("cursed-win", "blessed-loss"):
        return "win" if category == "cursed-win" else "loss"
    return category


def mover_result(category: str | None, ignore_fifty: bool) -> int | None:
    """The rank of what a move with this category (for the opponent) leaves the mover (_MOVER_RESULT); None - unknown."""
    if category is None:
        return None
    if category in _MOVER_RESULT:
        return _MOVER_RESULT[category]
    return (_FIFTY_IGNORED if ignore_fifty else _FIFTY_KEPT).get(category)


def _distance(move: JsonObject) -> int:
    """How far the move leaves the game from its end, in plies: the distance to mate, else to the zeroing move."""
    for key in ("dtm", "dtz"):
        value = move.get(key)
        if isinstance(value, int):
            return abs(value)
    return 0


def _replies(board: chess.Board, uci: str) -> int:
    """How many legal replies the opponent has after the move."""
    after = board.copy(stack=False)
    after.push(chess.Move.from_uci(uci))
    return after.legal_moves.count()


def _best(board: chess.Board, candidates: Sequence[JsonObject], result: int) -> JsonObject:
    """The best candidate for the mover's result (see the module description); ties keep the tablebase's order."""
    if result < 0:
        return max(candidates, key=_distance)
    if result > 0:
        return min(candidates, key=_distance)
    return min(candidates, key=lambda move: _replies(board, str(move["uci"])))


def choose(
    board: chess.Board, moves: Sequence[JsonObject], level: str, rng: random.Random, ignore_fifty: bool = False
) -> JsonObject | None:
    """
    The computer's move from the tablebase's move list for the side to move of board, at the strength of level
    (LEVELS); None - no legal move in the list. Moves whose category is unknown are left out, unless no move has one.
    """
    legal = [move for move in moves if chess.Move.from_uci(str(move["uci"])) in board.legal_moves]
    known = [(mover_result(move.get("category"), ignore_fifty), move) for move in legal]
    rated = [(result, move) for result, move in known if result is not None]
    if not rated:
        return legal[0] if legal else None
    top = max(result for result, _ in rated)
    candidates = [move for result, move in rated if result == top]
    best = _best(board, candidates, top)
    others = [move for move in candidates if move is not best]
    if not others or rng.random() < LEVELS[level]:
        return best
    return rng.choice(others)
