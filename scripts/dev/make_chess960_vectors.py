"""
Reference positions for the client's Chess960 rules (task 48.35): random Fischer games played by python-chess - the
library the server judges 960 moves with (src/services/chess960.py, game_engine.legal_move) - written to
frontend/src/components/chess960/__tests__/chess960Vectors.json, which the client's rules class is compared against
move by move: each ply is [Shredder-FEN, legal moves in the server's UCI notation, the move, its SAN, "" / "+" / "#" /
"=" for what the side to move then faces]; the position after a ply is the next ply's, after the last one the game's
"end".

A castling move is taken whenever one is legal with probability CASTLE_BIAS, and a back-rank piece is developed with
probability DEVELOP_BIAS, so many positions offer castling, from many setups; the rest are random legal moves. The seed
is fixed: the file is reproducible and changes only when this script or python-chess changes. Run from the repository root:

    uv run python scripts/dev/make_chess960_vectors.py
"""

import json
import random
from pathlib import Path
from typing import Any

import chess

OUT = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "chess960" / "__tests__"
       / "chess960Vectors.json")
# The seed of the games: a fixed number keeps the file reproducible.
SEED = 960_48_35
# How many games and how many plies each at most: castling happens in the opening, so many short games cover more
# setups and more castling positions than a few long ones (about 1500 positions, about 300 KB).
GAMES = 96
MAX_PLIES = 16
# How often a legal castling move is taken when there is one: castling is the rule chess.js does not know.
CASTLE_BIAS = 0.3
# How often a piece is developed off its back rank (not the king, not a pawn) when it can be: random moves alone rarely
# clear the squares between king and rook, so few positions would offer castling at all.
DEVELOP_BIAS = 0.6
# Setups that test castling edges: the king next to its rook (b1+a1, g1+h1), the king on its castling square already
# (g1 with the rook on h1: castling moves only the rook), a rook on the king's target square (f1 / d1).
EDGE_SETUPS = (0, 959, 518, 534, 440, 96, 863)


def _game(number: int, rng: random.Random) -> dict[str, Any]:
    board = chess.Board.from_chess960_pos(number)
    plies = []
    for _ in range(MAX_PLIES):
        if board.is_game_over(claim_draw=False):
            break
        legal = list(board.generate_legal_moves())
        castles = [move for move in legal if board.is_castling(move)]
        home = chess.BB_RANK_1 if board.turn == chess.WHITE else chess.BB_RANK_8
        develop = [move for move in legal if not board.is_castling(move) and chess.BB_SQUARES[move.from_square] & home
                   and board.piece_type_at(move.from_square) not in (chess.KING, chess.PAWN)]
        if castles and rng.random() < CASTLE_BIAS:
            move = rng.choice(castles)
        elif develop and rng.random() < DEVELOP_BIAS:
            move = rng.choice(develop)
        else:
            move = rng.choice(legal)
        # One ply: the position, its legal moves (space-separated, sorted), the move, its SAN and what the side to move
        # then faces ("" / "+" check / "#" mate / "=" stalemate); the position after it is the next ply's, the last
        # one is the game's "end".
        san = board.san(move)
        before = board.fen(shredder=True)
        board.push(move)
        state = "#" if board.is_checkmate() else "+" if board.is_check() else "=" if board.is_stalemate() else ""
        plies.append([before, " ".join(sorted(m.uci() for m in legal)), move.uci(), san, state])
    return {"number": number, "plies": plies, "end": board.fen(shredder=True)}


def main() -> None:
    rng = random.Random(SEED)
    numbers = list(EDGE_SETUPS) + [rng.randrange(960) for _ in range(GAMES - len(EDGE_SETUPS))]
    games = [_game(number, rng) for number in numbers]
    OUT.write_text(json.dumps({"source": "python-chess " + chess.__version__, "seed": SEED, "games": games},
                              separators=(",", ":")), encoding="utf-8")
    positions = sum(len(game["plies"]) for game in games)
    castles = sum(1 for game in games for ply in game["plies"] if ply[3].startswith("O-O"))
    offered = sum(1 for game in games for ply in game["plies"]
                  if any(chess.Board(ply[0], chess960=True).is_castling(chess.Move.from_uci(uci)) for uci in ply[1].split()))
    print(f"{OUT.name}: {len(games)} games, {positions} positions ({offered} with castling legal), {castles} castling "
          f"moves, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
