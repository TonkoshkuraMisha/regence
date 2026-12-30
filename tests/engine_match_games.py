"""
A made-up rated game and its engine review for the engine match tests (task 58.1): a fixed sequence of legal moves (a
seeded choice, no engine) and a review where White always plays the "best move" and Black never does. Shared by
tests/test_engine_match.py and tests/integration/test_engine_match_races.py (a plain helper module, never conftest).
"""

import random

import chess
import chess.pgn

PLIES = 90


def made_up_game(seed: int = 58, plies: int = PLIES) -> tuple[str, list[dict]]:
    """(PGN, review moves): every move legal, the evaluation level (0), White's move always the review's best move."""
    rng = random.Random(seed)
    board = chess.Board()
    game = chess.pgn.Game()
    node = game
    moves = []
    while len(moves) < plies:
        legal = sorted(board.legal_moves, key=lambda move: move.uci())
        if len(legal) < 2:   # keep every position a real choice and the game going
            break
        move = rng.choice(legal)
        other = next(candidate for candidate in legal if candidate != move)
        white = board.turn == chess.WHITE
        moves.append({"ply": len(moves) + 1, "move_number": board.fullmove_number, "color": "white" if white else "black",
                      "uci": move.uci(), "best_move_uci": move.uci() if white else other.uci(), "eval_cp": 0, "mate": None,
                      "cp_loss": 0 if white else 40, "phase": "opening" if board.fullmove_number <= 10 else "middlegame"})
        node = node.add_variation(move)
        board.push(move)
        if board.is_game_over():
            moves.pop()
            node.parent.variations.pop()
            board.pop()
            break
    return str(game), moves
