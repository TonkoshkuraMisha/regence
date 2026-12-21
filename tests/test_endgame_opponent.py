"""
The trainers' computer side at a chosen strength (task 48.26, src/services/endgame_opponent.py): the pure choice from a
tablebase move list with a fixed random source, and the HTTP path of POST /analysis/tablebase with a level and the
50-move rule left out (the tablebase server is replaced - CI makes no network calls).
"""

import random

import chess
import pytest

from src.services import endgame_opponent, tablebase

API = "/api/v1/analysis/tablebase"
# Black's lone king against king and queen: every black move loses; the tablebase lists the longest resistance first
# only by its own order, so the list below is shuffled on purpose (the longest is d5e6, 30 plies to mate).
KQK_BLACK = "8/8/8/3k4/8/8/8/KQ6 b - - 0 1"
DEFENDER_MOVES = [
    {"uci": "d5c4", "category": "win", "dtm": 18, "dtz": 18},
    {"uci": "d5e6", "category": "win", "dtm": 30, "dtz": 30},
    {"uci": "d5e5", "category": "win", "dtm": 22, "dtz": 22},
    {"uci": "d5c6", "category": "win", "dtm": 20, "dtz": 20},
]


def _rng(value: float, pick: int = 0) -> random.Random:
    """A random source whose random() is value and whose choice() takes the pick-th item."""
    class Fixed(random.Random):
        def random(self) -> float:
            return value

        def choice(self, seq):  # type: ignore[override]
            return seq[pick]
    return Fixed()


def test_perfect_defender_resists_longest_whatever_the_list_order():
    board = chess.Board(KQK_BLACK)
    for value in (0.0, 0.99):
        assert endgame_opponent.choose(board, DEFENDER_MOVES, "perfect", _rng(value))["uci"] == "d5e6"


@pytest.mark.parametrize(("level", "value", "best"), [
    ("novice", 0.19, True), ("novice", 0.2, False), ("club", 0.49, True), ("club", 0.5, False),
    ("strong", 0.79, True), ("strong", 0.8, False),
])
def test_a_weaker_level_plays_the_best_move_with_its_probability(level, value, best):
    move = endgame_opponent.choose(chess.Board(KQK_BLACK), DEFENDER_MOVES, level, _rng(value))
    assert (move["uci"] == "d5e6") is best


def test_a_weaker_level_never_picks_a_worse_result():
    # Rook against knight, white to move and drawing: a move that hangs the rook (category "win" for black) is never a
    # candidate, at any level.
    board = chess.Board("8/8/8/3k4/8/2n5/8/R3K3 w - - 0 1")
    moves = [{"uci": "a1a3", "category": "draw"}, {"uci": "a1c1", "category": "draw"},
             {"uci": "a1a2", "category": "win", "dtm": 40}]
    seen = {endgame_opponent.choose(board, moves, "novice", random.Random(seed))["uci"] for seed in range(200)}
    assert seen == {"a1a3", "a1c1"}


def test_a_drawing_attacker_prefers_the_move_that_leaves_the_fewest_replies():
    # White rook and king against a black knight: a1d1 checks nothing but a1a5 checks the king on d5 - fewer replies.
    board = chess.Board("8/8/8/3k4/8/2n5/8/R3K3 w - - 0 1")
    moves = [{"uci": "a1a3", "category": "draw"}, {"uci": "a1a5", "category": "draw"}]
    counts = {}
    for uci in ("a1a3", "a1a5"):
        after = board.copy()
        after.push_uci(uci)
        counts[uci] = after.legal_moves.count()
    expected = min(counts, key=lambda uci: counts[uci])
    assert endgame_opponent.choose(board, moves, "perfect", _rng(0.0))["uci"] == expected


def test_the_fifty_move_rule_left_out_turns_cursed_into_plain():
    board = chess.Board(KQK_BLACK)
    moves = [{"uci": "d5c4", "category": "draw"}, {"uci": "d5e6", "category": "cursed-win", "dtz": 120}]
    # With the rule a cursed win for the opponent is a draw for the mover - as good as the plain draw.
    assert endgame_opponent.mover_result("cursed-win", ignore_fifty=False) == 0
    # Without it, it is a loss: the plain draw is the only candidate.
    assert endgame_opponent.choose(board, moves, "perfect", _rng(0.0), ignore_fifty=True)["uci"] == "d5c4"
    assert endgame_opponent.plain_category("blessed-loss", ignore_fifty=True) == "loss"
    assert endgame_opponent.plain_category("blessed-loss", ignore_fifty=False) == "blessed-loss"


# Rook against knight, white to move: five legal rook moves, one per category below.
ROOK_BOARD = "8/8/8/3k4/8/2n5/8/R3K3 w - - 0 1"


@pytest.mark.parametrize(("categories", "expected"), [
    # The categories are the opponent's after the move (as the tablebase and the engine fallback give them).
    ({"a1a3": "maybe-loss", "a1a4": "draw"}, "a1a3"),          # a likely win beats a sure draw (cold audit 21.12)
    ({"a1a3": "maybe-loss", "a1a4": "loss"}, "a1a4"),          # ...and a sure win beats a likely one
    ({"a1a3": "maybe-win", "a1a4": "win"}, "a1a3"),            # a likely loss resists better than a sure one
    ({"a1a3": "maybe-win", "a1a4": "draw"}, "a1a4"),           # ...and a draw beats a likely loss
])
def test_likely_results_rank_between_the_draw_and_the_sure_result(categories, expected):
    """
    Task 39.106: the engine fallback (tablebase.engine_category) and the tablebase both give maybe-win / maybe-loss, and
    the choice dropped such moves as unknown - "perfect" played a draw instead of the engine's +3.
    """
    moves = [{"uci": uci, "category": category} for uci, category in categories.items()]
    assert endgame_opponent.choose(chess.Board(ROOK_BOARD), moves, "perfect", _rng(0.0))["uci"] == expected


def test_a_weak_level_still_plays_weaker_when_every_move_is_only_likely():
    """39.106: with every category maybe-*, the level used to be ignored (the first move, the engine's best, always)."""
    moves = [{"uci": uci, "category": "maybe-loss"} for uci in ("a1a3", "a1a4", "a1a5")]
    board = chess.Board(ROOK_BOARD)
    assert endgame_opponent.choose(board, moves, "perfect", _rng(0.99))["uci"] == "a1a3"
    assert endgame_opponent.choose(board, moves, "novice", _rng(0.99, pick=1))["uci"] != "a1a3"


def test_no_legal_move_in_the_list_is_none_and_unknown_categories_fall_back_to_the_first():
    board = chess.Board(KQK_BLACK)
    assert endgame_opponent.choose(board, [{"uci": "a1a2", "category": "win"}], "perfect", _rng(0.0)) is None
    unknown = [{"uci": "d5c4", "category": None}, {"uci": "d5e6", "category": None}]
    assert endgame_opponent.choose(board, unknown, "novice", _rng(0.99))["uci"] == "d5c4"


@pytest.fixture
def tables(monkeypatch):
    fens: list[str] = []

    async def fake(fen: str) -> dict:
        fens.append(fen)
        return {"category": "loss", "dtm": -30, "dtz": -30, "moves": DEFENDER_MOVES}

    monkeypatch.setattr(tablebase, "_fetch", fake)
    return fens


def test_http_level_answers_with_the_levels_reply(client, tables):
    body = client.post(API, json={"fen": KQK_BLACK, "level": "perfect"}).json()
    assert body["best"]["uci"] == "d5e6" and body["category"] == "loss"
    # Without a level - the tablebase's first move, as before.
    assert client.post(API, json={"fen": KQK_BLACK}).json()["best"]["uci"] == "d5c4"
    assert client.post(API, json={"fen": KQK_BLACK, "level": "grandmaster"}).status_code == 422


def test_http_ignore_fifty_looks_up_the_position_with_a_zero_clock(client, tables, monkeypatch):
    async def cursed(fen: str) -> dict:
        tables.append(fen)
        return {"category": "blessed-loss", "dtz": -130, "moves": DEFENDER_MOVES}

    monkeypatch.setattr(tablebase, "_fetch", cursed)
    fen = "8/8/8/3k4/8/8/8/KQ6 b - - 77 90"
    assert client.post(API, json={"fen": fen, "ignore_fifty": True}).json()["category"] == "loss"
    assert tables[-1] == "8/8/8/3k4/8/8/8/KQ6 b - - 0 90"
