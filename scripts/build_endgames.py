# --- FILE: scripts/build_endgames.py ---
"""
Endgame trainer exercises (task 14.4) -> frontend/src/content/endgames.json. Every position is verified against
the endgame tablebases (settings.TABLEBASE_URL): the result for the player's side must match the goal (a win for
mate/promote/convert, a draw for draw) and is written into the exercise as "result" (task 53.1: the client's data test
holds the goal to it), and for mates the optimum is recorded - moves to mate per the tablebases.

An exercise whose default lesson-progress identifier ("endgame-" + id) is a school lesson's id carries its own as
"progress" (PROGRESS_IDS, task 39.175).

The player plays the side to move unless an entry names the other side: then the computer side has the first move (a
defence where the attacker starts, task 53.1; components/learn/EndgameTrainer.tsx plays that move first). A position has
at most MAX_PIECES pieces, the most the trainer's tablebase lookup takes (src/services/tablebase.py).

    python scripts/build_endgames.py
"""

import json
import math
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.services.tablebase import MAX_PIECES  # noqa: E402 - the project root is on the path only after the line above

OUT = Path(__file__).resolve().parents[1] / "frontend" / "src" / "content" / "endgames.json"

# (id, FEN, goal) or (id, FEN, goal, the player's side when it is not the side to move). Goals: mate - deliver mate;
# promote - queen the pawn without throwing away the win; convert - leave the opponent a lone king without throwing away
# the win; draw - hold the draw.
EXERCISES: list[tuple[str, ...]] = [
    ("kq_center", "8/8/8/4k3/8/8/8/KQ6 w - - 0 1", "mate"),
    ("kq_far", "8/8/3k4/8/8/8/1Q6/6K1 w - - 0 1", "mate"),
    ("kr_edge", "4k3/8/8/8/8/8/8/R3K3 w - - 0 1", "mate"),
    ("kr_center", "8/8/8/4k3/8/8/8/R3K3 w - - 0 1", "mate"),
    ("kr_box", "8/8/2k5/8/8/8/8/1R2K3 w - - 0 1", "mate"),
    ("bb_corner", "7k/8/5K2/8/8/8/8/2B2B2 w - - 0 1", "mate"),
    ("bb_center", "8/8/8/4k3/8/8/8/2B1KB2 w - - 0 1", "mate"),
    ("bn_near", "k7/8/1K6/8/8/8/8/3BN3 w - - 0 1", "mate"),
    ("bn_corner", "7k/8/5K2/8/8/8/8/2B1N3 w - - 0 1", "mate"),
    ("square_win", "8/8/8/k7/8/8/6P1/7K w - - 0 1", "promote"),
    ("square_race", "8/8/8/8/2k5/8/6P1/7K w - - 0 1", "promote"),
    ("kp_key_square", "8/8/4k3/8/3K4/3P4/8/8 w - - 0 1", "promote"),
    ("two_pawns", "8/8/8/4k3/8/8/3PP3/4K3 w - - 0 1", "promote"),
    ("two_pawns_connected", "8/8/3k4/8/8/8/5PP1/6K1 w - - 0 1", "promote"),
    ("lucena", "1K1k4/1P6/8/8/8/8/r7/2R5 w - - 0 1", "promote"),
    ("kp_sixth", "3k4/8/2KP4/8/8/8/8/8 w - - 0 1", "promote"),
    ("rook_behind_pawn", "8/8/8/P7/8/6k1/8/R5K1 w - - 0 1", "promote"),
    ("q_vs_pawn", "8/8/8/8/8/1K6/5kp1/7Q w - - 0 1", "convert"),
    ("rook_vs_pawn", "8/8/8/8/8/3k4/2p5/K5R1 w - - 0 1", "convert"),
    ("q_vs_knight", "8/8/8/3k4/3n4/8/8/KQ6 w - - 0 1", "convert"),
    ("q_vs_rook", "8/8/8/3k4/8/2r5/8/KQ6 w - - 0 1", "convert"),
    ("bishop_vs_knight", "6B1/8/8/n7/4P2K/8/5k2/8 w - - 0 1", "promote"),
    ("kp_opposition_def", "4k3/8/8/4K3/4P3/8/8/8 b - - 0 1", "draw"),
    ("rook_pawn_def", "7k/8/6K1/7P/8/8/8/8 b - - 0 1", "draw"),
    ("wrong_bishop", "7k/8/5K2/7P/8/3B4/8/8 b - - 0 1", "draw"),
    ("philidor", "4k3/8/r7/4PK2/8/8/8/4R3 b - - 0 1", "draw"),
    ("rook_vs_bishop_def", "8/8/8/3k4/8/3b4/8/K2R4 b - - 0 1", "draw"),
    ("rook_vs_knight_def", "8/8/8/8/4k3/4n3/8/1K1R4 b - - 0 1", "draw"),
    ("q_vs_c_pawn_def", "8/6K1/8/Q7/8/8/2pk4/8 b - - 0 1", "draw"),
    ("q_vs_a_pawn_def", "8/6K1/8/8/Q7/8/p1k5/8 b - - 0 1", "draw"),
    ("opposite_bishops_def", "8/8/2b1k3/4P3/3K4/2B5/8/8 b - - 0 1", "draw"),
    ("vancura", "R7/6k1/P4r2/8/8/8/8/K7 b - - 0 1", "draw"),
    # Fortresses (27.9, course module T5.2): any drawing move counts.
    ("fortress_q_vs_rook", "3Q4/6pk/5r2/3K4/8/8/8/8 b - - 0 1", "draw"),
    ("fortress_opposite_bishops", "8/8/4k3/2b5/4PP2/3K4/8/3B4 b - - 0 1", "draw"),
    # Studies by long-dead composers (27.9, entries in ATTRIBUTION.md). The key move of each is the only move that keeps
    # the result per the tablebases (checked below), which also confirms the position was copied from the source correctly.
    ("study_saavedra", "8/8/1KP5/3r4/8/8/8/k7 w - - 0 1", "promote"),
    ("study_reti", "7K/8/k1P5/7p/8/8/8/8 w - - 0 1", "draw"),
    ("study_kling_horwitz", "3R4/5k2/3K4/3P4/8/8/8/3r4 b - - 0 1", "draw"),
    ("study_troitzky_1909", "1q6/2n5/8/8/N2k4/6Q1/3K4/8 w - - 0 1", "mate"),
    ("study_grigoriev_1928", "6K1/8/pp5p/8/7k/3PP3/8/8 w - - 0 1", "promote"),
    ("study_grigoriev_1930", "8/p2p4/8/8/8/k7/5P1P/7K w - - 0 1", "promote"),
    ("study_grigoriev_1936", "8/8/8/3k3p/7P/7K/4P3/8 w - - 0 1", "promote"),
    ("study_grigoriev_1936_draw", "8/8/4pk2/8/8/2p5/2P5/1K6 w - - 0 1", "draw"),
    # Classic positions the trainer lacked (task 53.1, the owner's list of 23.12.2026), each checked against the tablebases.
    # Pawn endings: triangulation wins the opposition with a spare tempo.
    ("kp_triangulation", "2k5/8/p1P5/P2K4/8/8/8/8 w - - 0 1", "promote"),
    # Queen against a pawn on the seventh: a centre pawn loses; a bishop's or rook's pawn draws even with White to move
    # (stalemate tricks), unless the attacking king is near enough.
    ("q_vs_d_pawn", "Q7/8/8/8/7K/8/3pk3/8 w - - 0 1", "convert"),
    ("q_vs_c_pawn_white_starts", "Q7/8/8/7K/8/8/2pk4/8 w - - 0 1", "draw", "black"),
    ("q_vs_a_pawn_white_starts", "3Q4/8/8/7K/8/8/pk6/8 w - - 0 1", "draw", "black"),
    ("q_vs_a_pawn_king_near", "3Q4/8/8/8/1K6/8/pk6/8 w - - 0 1", "convert"),
    # Rook endings: two connected pawns on the sixth beat a rook; the defences of the rook ending; the rule of five.
    ("pawns_vs_rook", "7k/8/1PP5/8/8/8/7K/1r6 w - - 0 1", "promote"),
    ("rook_last_rank_def", "1r4k1/R7/5KP1/8/8/8/8/8 w - - 0 1", "draw", "black"),
    ("rook_short_side_def", "4K3/4P1k1/8/8/8/8/r7/5R2 b - - 0 1", "draw"),
    ("rook_short_side_win", "4K3/4P1k1/8/8/8/8/r7/5R2 w - - 0 1", "promote"),
    ("rook_frontal_def", "1r6/4k3/8/8/6P1/6K1/5R2/8 w - - 0 1", "draw", "black"),
    ("rook_a_pawn_def", "R7/P5k1/8/8/8/8/r7/4K3 w - - 0 1", "draw", "black"),
    ("rook_rule_of_five", "3r4/8/8/6k1/3P4/3K4/8/5R2 w - - 0 1", "promote"),
    ("rook_f_h_pawns_def", "8/6k1/8/R4K2/5P1P/8/8/1r6 b - - 0 1", "draw"),
    ("rook_two_vs_one_def", "8/5k2/1r4p1/8/5PP1/5K2/8/R7 w - - 0 1", "draw", "black"),
    # Minor pieces: Centurini's bishop ending; a knight alone stops a rook's pawn.
    ("centurini", "2KB4/1P6/2k5/8/8/8/7b/8 w - - 0 1", "promote"),
    ("knight_vs_rook_pawn_def", "8/7n/5K1P/8/8/8/8/k7 w - - 0 1", "draw", "black"),
    # More bishops of one colour (task 53.5): with the defending king too far, the stronger side's bishop reaches the
    # queening square by the short diagonal (a7-b8) and drives the defender's bishop off the long one (four first moves
    # keep the win); a king in front of the pawn on a square of the other colour holds. Bishop and knight hold a draw
    # against a rook when they keep together, next to their king. None of the three starts in check.
    ("same_bishops_win", "8/K7/1P2k3/8/8/8/7b/4B3 w - - 0 1", "promote"),
    ("same_bishops_def", "3b4/1k6/1P6/2K5/8/2B5/8/8 w - - 0 1", "draw", "black"),
    ("bn_vs_rook_def", "5k2/4b3/6n1/8/3K4/8/7R/8 w - - 0 1", "draw", "black"),
    # Unequal material: queen against rook (Philidor's position, the third-rank defence); rook and bishop against rook
    # (Philidor's position, won by a single move; the Cochrane and second-rank defences hold).
    ("q_vs_r_philidor", "1k6/1r6/2K5/Q7/8/8/8/8 w - - 0 1", "convert"),
    ("q_vs_r_third_rank", "3k4/5Q2/1r6/3K4/8/8/8/8 w - - 0 1", "convert"),
    ("rb_vs_r_philidor", "3k4/4r3/3K4/3B4/8/8/8/5R2 w - - 0 1", "convert"),
    ("rb_vs_r_cochrane_def", "4k3/R7/8/4K3/4B3/8/4r3/8 w - - 0 1", "draw", "black"),
    ("rb_vs_r_second_rank_def", "8/8/7r/8/3bk3/8/2R1K3/8 w - - 0 1", "draw"),
]
STUDY_PREFIX = "study_"
LIMITS = {"promote": 30, "convert": 30, "draw": 15}
MATE_SLACK = 8
# Exercises whose move limit differs from LIMITS: Lucena's bridge is built in fewer moves; the rule of five takes 22 moves
# to queen with best play on both sides (the tablebases' first moves, counted when the position was added), more than 30
# leaves room for a human.
LIMIT_OVERRIDES = {"lucena": 25, "rook_rule_of_five": 40}
# Exercises whose default lesson-progress identifier ("endgame-" + id, "_" as "-") is a school lesson's id: each writes
# its own (task 39.175), else a passed lesson marked the exercise passed and the other way round, and a Big Course module
# with both steps counted them as one. Written into the exercise as "progress"; the client's progressId
# (components/learn/EndgameTrainer.tsx) and the server's client_content.endgame_progress_id read it, and
# tests/test_endgame_progress_ids.py holds every exercise's identifier apart from every lesson's.
PROGRESS_IDS = {
    "lucena": "endgame-exercise-lucena",
    "wrong_bishop": "endgame-exercise-wrong-bishop",
    "bishop_vs_knight": "endgame-exercise-bishop-vs-knight",
    "rook_vs_pawn": "endgame-exercise-rook-vs-pawn",
}
# The tablebase result for the side not to move: the same position seen from the other side. Other categories (a win or
# loss only past the 50-move rule, the engine's maybe-*) are left as they are on purpose: neither is "win" nor "draw",
# so the goal check below stops the build.
OTHER_SIDE = {"win": "loss", "loss": "win", "draw": "draw"}


def probe(fen: str) -> dict[str, Any]:
    """Requests the evaluation and the optimal move count of a position from the endgame tablebases."""
    from src.core.config import settings

    url = settings.TABLEBASE_URL + "?" + urllib.parse.urlencode({"fen": fen})
    request = urllib.request.Request(url, headers={"User-Agent": "regence-endgame-trainer"})
    answer: dict[str, Any] = json.load(urllib.request.urlopen(request, timeout=15))
    return answer


def main() -> None:
    """Checks the canonical endgame trainer positions against Syzygy tablebases."""
    result = []
    for exercise_id, fen, goal, *named_side in EXERCISES:
        board = chess.Board(fen)
        assert board.is_valid() and not board.is_game_over(), exercise_id
        if len(board.piece_map()) > MAX_PIECES:
            raise SystemExit(f"{exercise_id}: more than {MAX_PIECES} pieces, the trainer's tablebase lookup refuses it")
        to_move = "white" if board.turn else "black"
        side = named_side[0] if named_side else to_move
        if side not in ("white", "black"):
            raise SystemExit(f"{exercise_id}: the player's side is white or black, not {side}")
        if goal == "mate" and side != to_move:
            raise SystemExit(f"{exercise_id}: a mate's optimum is counted from the player's move, the player must move first")
        data = probe(fen)
        category = str(data.get("category"))
        players = category if side == to_move else OTHER_SIDE.get(category, category)
        expected = "draw" if goal == "draw" else "win"
        if players != expected:
            raise SystemExit(f"{exercise_id}: tablebases say {players} for {side}, but the goal is {expected}")
        keys = [move["san"] for move in data["moves"] if move["category"] == data["moves"][0]["category"]]
        if exercise_id.startswith(STUDY_PREFIX) and len(keys) != 1:
            raise SystemExit(f"{exercise_id}: a study needs a single key move, the tablebases keep the result with {keys}")
        optimum = math.ceil(data["dtm"] / 2) if goal == "mate" and data.get("dtm") else None
        if goal == "mate" and optimum is None:
            raise SystemExit(f"{exercise_id}: the tablebases give no distance to mate, the optimum cannot be set")
        limit = LIMIT_OVERRIDES.get(exercise_id) or (optimum + MATE_SLACK if optimum else LIMITS[goal])
        entry: dict[str, object] = {"id": exercise_id, "fen": fen, "goal": goal, "limit": limit, "optimum": optimum,
                                    "side": side, "result": players}
        if exercise_id in PROGRESS_IDS:
            entry["progress"] = PROGRESS_IDS[exercise_id]
        result.append(entry)
        print(f"{exercise_id:26} {goal:8} {side:5} {players:5} optimum={optimum} limit={limit}", flush=True)
        time.sleep(0.6)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(result)} exercises -> {OUT}")


if __name__ == "__main__":
    main()
