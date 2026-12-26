"""
A bot that is winning does not repeat a position (task 41.45): a tester's games against a historical bot ended in a draw by
threefold repetition with the bot a queen and a rook up. The bot game runs in the browser and the bot's move is asked for by
FEN alone (POST /bots/move, /bots/custom-move), so the bot could not know a position had already been on the board; the
client now also sends the positions since the last irreversible move (seen_positions), and the bot, while its best
candidate is at least REPETITION_AVOID_CP ahead, drops the candidates that bring a seen position back - if some other
candidate keeps it as far ahead. Level or worse, nothing changes: a repetition may be the bot's best result then.

Pure rules, no engine or database; the positions are the client's word, and a false one only changes the bot's own choice.
"""

from collections.abc import Collection

import chess

from src.services.game_engine import fen_of

# How far ahead (cp, for the bot) the bot must be to refuse a repetition: a pawn - a clearly better position.
REPETITION_AVOID_CP = 100
# How many earlier positions a request may carry: a repetition needs no irreversible move in between, and the fifty-move
# rule ends a game after 100 such half-moves.
MAX_SEEN_POSITIONS = 120


def position_key(fen: str) -> str:
    """The part of a FEN that decides a repetition here: the pieces, the side to move and the castling rights. The en-passant
    square is left out (chess.js and python-chess write it under different rules); at worst a position is taken as seen a
    little too readily, which only makes a winning bot avoid it."""
    return " ".join(fen.split(" ")[:3])


def avoid_repetition(
        board: chess.Board, scores: dict[chess.Move, float], seen: Collection[str],
        threshold: float = REPETITION_AVOID_CP,
) -> dict[chess.Move, float]:
    """
    The candidates (move -> cp for the side to move) a winning bot may choose from: without the moves that bring back a seen
    position, as long as another candidate stays at least threshold ahead; otherwise all of them unchanged.
    """
    if not seen or not scores or max(scores.values()) < threshold:
        return scores
    keys = {position_key(fen) for fen in seen}
    fresh = {}
    for move, cp in scores.items():
        board.push(move)
        repeats = position_key(fen_of(board)) in keys   # a Fischer position is compared in Shredder-FEN, as sent
        board.pop()
        if not repeats and cp >= threshold:
            fresh[move] = cp
    return fresh or scores


def substitute_reference(
        reference: chess.Move | None, scores: dict[chess.Move, float], kept: dict[chess.Move, float],
) -> chess.Move | None:
    """
    The reference move after avoid_repetition (cold review 08.12, D-12, task 45.18): when the reference itself brought a
    seen position back and was dropped, the bot used to choose with no reference at all - at full strength. The kept
    candidate whose evaluation is closest to the dropped reference's takes its place (on a tie the weaker one), so the
    strength window stays where the bot's level put it.
    """
    if reference is None or reference in kept:
        return reference
    if reference not in scores or not kept:
        return None
    target = scores[reference]
    return min(kept, key=lambda move: (abs(kept[move] - target), kept[move]))
