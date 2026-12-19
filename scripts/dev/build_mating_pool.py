"""
Builds the mating-technique trainer's position pools (task 48.26): frontend/src/content/matingTechnique.json.

Every class (CLASSES) is a material balance with its side to move, its goal and a quality filter. Positions are placed at
random (kings, pieces, pawns within the class's files and ranks), kept only when legal, not in check, not over and not
bare material, and then looked up in the endgame tablebase at TABLEBASE_URL (only the FEN leaves, with a generic client
name - like src/services/tablebase.py):
- a mating class keeps a win for the side to move with at least the class's distance to mate (no mates in two);
- an exotic class ("longer than 50 moves") keeps a win, plain or past the 50-move rule ("cursed"), with at least
  EXOTIC_MIN_DTM plies to mate;
- a holding class keeps a draw where at least MIN_TRAPS of the defender's moves lose (a position with pitfalls).
The optimum of a mate is the tablebase's distance to mate turned into the player's moves.

The raw lookups are kept in a resumable cache (--raw), so a stopped run goes on where it was. Run:
    python scripts/dev/build_mating_pool.py --raw mating_raw.json
"""

import argparse
import json
import os
import random
import time
from pathlib import Path

import chess
import httpx

TABLEBASE_URL = os.environ.get("TABLEBASE_URL", "https://tablebase.lichess.ovh/standard")
USER_AGENT = "regence-endgame-trainer"
OUT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "content" / "matingTechnique.json"
# A pause between lookups, s: the public tablebase server answers about one lookup a second from an address.
PAUSE_S = 1.1
# The pause after a "too many requests" answer, s.
BACKOFF_S = 10
# A holding position: at least this many of the defender's moves lose.
MIN_TRAPS = 2
# How many positions each class's pool has.
POOL_SIZE = 20
# An exotic class has fewer: its wins are rare among random placements.
EXOTIC_POOL_SIZE = 12

# Classes whose lone defending king starts on its own back rank: random placements of these are almost always draws, the
# wins (Philidor's rook and bishop against rook) need the king pushed to the edge.
EDGE_KING = {"krbkr"}

# id -> (section, white pieces, black pieces, side to move, kind, least distance to mate in plies, pawn files,
#        pawn ranks counted from the pawn's own side, placements to try)
CLASSES: dict[str, tuple[str, str, str, str, str, int, str | None, list[int] | None, int]] = {
    "kp": ("basic", "KP", "K", "w", "win", 25, None, None, 300),
    "kq": ("basic", "KQ", "K", "w", "win", 14, None, None, 200),
    "kr": ("basic", "KR", "K", "w", "win", 22, None, None, 200),
    "krr": ("basic", "KRR", "K", "w", "win", 9, None, None, 300),
    "kbb": ("basic", "KBB", "K", "w", "win", 26, None, None, 300),
    "kbn": ("basic", "KBN", "K", "w", "win", 50, None, None, 300),
    "kqkr": ("queen", "KQ", "KR", "w", "win", 35, None, None, 300),
    "kqkb": ("queen", "KQ", "KB", "w", "win", 18, None, None, 300),
    "kqkn": ("queen", "KQ", "KN", "w", "win", 18, None, None, 300),
    "kqkp": ("queen", "KQ", "KP", "w", "win", 18, None, [4, 5], 400),
    "kqkbb": ("queen", "KQ", "KBB", "w", "win", 30, None, None, 1200),
    "kqknn": ("queen", "KQ", "KNN", "w", "win", 30, None, None, 1200),
    "krkp": ("rook", "KR", "KP", "w", "win", 18, None, [3, 4, 5], 400),
    "krbkr": ("rook", "KRB", "KR", "w", "win", 30, None, None, 2500),
    "knnkp": ("beyondFifty", "KNN", "KP", "w", "exotic", 80, None, [1, 2, 3, 4], 2500),
    "kbbkn": ("beyondFifty", "KBB", "KN", "w", "exotic", 80, None, None, 2500),
    "hold_krkn": ("hold", "KR", "KN", "b", "draw", 0, None, None, 300),
    "hold_krkb": ("hold", "KR", "KB", "b", "draw", 0, None, None, 300),
    "hold_krbkr": ("hold", "KRB", "KR", "b", "draw", 0, None, None, 400),
    "hold_krnkr": ("hold", "KRN", "KR", "b", "draw", 0, None, None, 400),
    "hold_kpk": ("hold", "KP", "K", "b", "draw", 0, None, [2, 3, 4], 500),
    "hold_kqkp": ("hold", "KQ", "KP", "b", "draw", 0, "acfh", [6], 1500),
    "hold_kbpk": ("hold", "KBP", "K", "b", "draw", 0, "ah", [2, 3, 4, 5], 1500),
    "hold_krpkr": ("hold", "KRP", "KR", "b", "draw", 0, None, [3, 4, 5], 600),
}


def probe(client: httpx.Client, fen: str) -> dict | None:
    """The tablebase answer for the FEN; None - refused (an illegal position) or the server keeps failing."""
    for _ in range(8):
        try:
            response = client.get(TABLEBASE_URL, params={"fen": fen})
        except httpx.HTTPError:
            time.sleep(5)
            continue
        if response.status_code == 429:
            time.sleep(BACKOFF_S)
            continue
        time.sleep(PAUSE_S)
        return response.json() if response.status_code == 200 else None
    print(f"gave up on {fen}", flush=True)
    return None


def place(white: str, black: str, turn: str, files: str | None, ranks: list[int] | None, rng: random.Random,
          edge_king: bool = False) -> chess.Board:
    """
    A random legal placement of the material: not in check, not over, not bare material; edge_king - the black king on
    the 8th rank.
    """
    while True:
        board = chess.Board(None)
        board.turn = chess.WHITE if turn == "w" else chess.BLACK
        free = list(chess.SQUARES)
        rng.shuffle(free)
        for color, pieces in ((chess.WHITE, white), (chess.BLACK, black)):
            for symbol in pieces:
                piece = chess.Piece.from_symbol(symbol if color else symbol.lower())
                for i, square in enumerate(free):
                    if edge_king and piece == chess.Piece(chess.KING, chess.BLACK) and chess.square_rank(square) != 7:
                        continue
                    if piece.piece_type == chess.PAWN:
                        rank = chess.square_rank(square)
                        own_rank = rank if color else 7 - rank
                        if rank in (0, 7) or (ranks is not None and own_rank not in ranks):
                            continue
                        if files and chess.FILE_NAMES[chess.square_file(square)] not in files:
                            continue
                    board.set_piece_at(free.pop(i), piece)
                    break
        if (
            len(board.piece_map()) == len(white) + len(black)
            and board.is_valid()
            and not board.is_check()
            and not board.is_game_over()
            and not board.is_insufficient_material()
        ):
            return board


def traps(answer: dict) -> int:
    """How many of the side to move's moves hand the opponent a win."""
    return sum(1 for move in answer.get("moves") or [] if move.get("category") in ("win", "cursed-win"))


def accepted(kind: str, least_dtm: int, answer: dict) -> bool:
    """Whether the tablebase answer suits the class (see the module description)."""
    category, dtm = answer.get("category"), answer.get("dtm")
    if kind == "win":
        return category == "win" and isinstance(dtm, int) and dtm >= least_dtm
    if kind == "exotic":
        return category in ("win", "cursed-win") and isinstance(dtm, int) and dtm >= least_dtm
    return category == "draw" and traps(answer) >= MIN_TRAPS


def fill(raw: dict, raw_path: Path, only: list[str]) -> None:
    """Tops the classes' pools (only - these, else all) up to their size, saving the cache after every kept position."""
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=20) as client:
        for name, (_, white, black, turn, kind, least_dtm, files, ranks, tries) in CLASSES.items():
            if only and name not in only:
                continue
            kept = raw.setdefault(name, [])
            size = EXOTIC_POOL_SIZE if kind == "exotic" else POOL_SIZE
            seen = {entry["fen"] for entry in kept}
            rng = random.Random(f"{name}:{len(kept)}")
            if len(kept) > size:
                del kept[size:]
            for _ in range(tries):
                if len(kept) >= size:
                    break
                fen = place(white, black, turn, files, ranks, rng, name in EDGE_KING).fen()
                if fen in seen:
                    continue
                answer = probe(client, fen)
                if not answer or not accepted(kind, least_dtm, answer):
                    continue
                seen.add(fen)
                kept.append({"fen": fen, "category": answer.get("category"), "dtm": answer.get("dtm"), "traps": traps(answer)})
                raw_path.write_text(json.dumps(raw, indent=0), encoding="utf-8")
            print(f"{name}: {len(kept)}", flush=True)


def catalogue(raw: dict) -> dict:
    """The client's catalogue: classes in CLASSES order, each pool as [FEN, optimum in the player's moves]."""
    classes = []
    for name, (group, *_rest) in CLASSES.items():
        kind = CLASSES[name][4]
        positions = [[entry["fen"], (entry["dtm"] + 1) // 2 if kind != "draw" else 0] for entry in raw.get(name, [])]
        positions.sort(key=lambda position: position[1])
        classes.append(
            {
                "id": name,
                "group": group,
                "goal": "draw" if kind == "draw" else "mate",
                "side": "black" if CLASSES[name][3] == "b" else "white",
                "positions": positions,
            }
        )
    return {"classes": classes}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--raw", type=Path, required=True, help="the resumable cache of kept lookups")
    parser.add_argument("--offline", action="store_true", help="only rewrite the catalogue from the cache")
    parser.add_argument("--only", nargs="*", default=[], help="fill only these classes")
    parser.add_argument("--merge", type=Path, nargs="*", default=[], help="more caches to take classes from")
    args = parser.parse_args()
    raw = json.loads(args.raw.read_text(encoding="utf-8")) if args.raw.exists() else {}
    for extra in args.merge:
        for name, kept in json.loads(extra.read_text(encoding="utf-8")).items():
            if len(kept) > len(raw.get(name, [])):
                raw[name] = kept
    if not args.offline:
        fill(raw, args.raw, args.only)
    OUT.write_text(json.dumps(catalogue(raw), indent=1) + "\n", encoding="utf-8")
    print(f"written {OUT}")


if __name__ == "__main__":
    main()
