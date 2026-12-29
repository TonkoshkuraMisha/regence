# --- FILE: tests/test_eval_store.py ---
"""
The open evaluation base (task 54.3): moves pack and unpack (promotions, castling written as king-takes-rook), the
builder keeps the deepest search of a position and skips what would never be served, the lookup finds every stored key
and no other, refuses a key collision and a file of another format, and the mentor answers from the base without the
engine - yet the base is engine help like the engine itself: closed during one's own game with a person.
"""

import json
import random
import struct
import sys

import chess
import pytest

from scripts.build_eval_store import build
from src.core.config import settings
from src.services import eval_store, move_check
from src.services.eval_store import HEADER, MAGIC, EvalStore, pack_move, pack_record, position_key, unpack_move
from src.services.game_state import state_manager
from src.services.move_check import ENGINE_DEPTH, MATE_CP, PositionEval

ITALIAN = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
CASTLE = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
PROMOTE = "8/P7/8/8/8/8/8/k6K w - - 0 1"
MATE_IN_ONE = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
URL = "/api/v1/analysis/check-move"


def _key(fen: str) -> str:
    return " ".join(fen.split()[:4])


def _line(fen: str, *searches: tuple[int, dict]) -> str:
    return json.dumps({"fen": _key(fen), "evals": [{"pvs": [pv], "knodes": 1, "depth": depth} for depth, pv in searches]})


@pytest.mark.parametrize("uci", ["e2e4", "a7a8q", "a7a8n", "h2h1r", "b2b1b", "e1g1"])
def test_a_move_packs_into_sixteen_bits_and_back(uci):
    move = chess.Move.from_uci(uci)
    assert 0 <= pack_move(move) < 1 << 16
    assert unpack_move(pack_move(move)) == move


@pytest.fixture
def built(tmp_path):
    """A base built from a small dump: deepest search wins, shallow and broken lines are skipped."""
    lines = [
        _line(ITALIAN, (20, {"cp": 15, "line": "e1g1 f8c5"}), (31, {"cp": 40, "line": "d2d3 f8c5"})),
        _line(CASTLE, (25, {"cp": 0, "line": "e1h1 e8h8"})),  # castling as king-takes-rook
        _line(PROMOTE, (40, {"mate": 3, "line": "a7a8q a1b2"})),
        _line(MATE_IN_ONE, (60, {"mate": 1, "line": "a1a8"})),
        _line(chess.STARTING_FEN, (ENGINE_DEPTH - 1, {"cp": 20, "line": "e2e4"})),  # too shallow to serve
        _line("8/8/8/8/8/8/8/K6k w - -", (30, {"cp": 0, "line": "a1a5"})),  # illegal best move
        "not json",
        json.dumps({"fen": _key(ITALIAN), "evals": []}),
    ]
    dump = tmp_path / "evals.jsonl"
    dump.write_text("\n".join(lines) + "\n", encoding="utf-8")
    output = tmp_path / "evals.bin"
    counts = build(dump, output, tmp=tmp_path)
    return output, counts


def test_the_builder_keeps_the_deepest_search_and_skips_what_is_never_served(built):
    output, counts = built
    assert counts == {"read": 8, "kept": 4, "skipped": 4, "duplicates": 0}
    store = EvalStore(output)
    try:
        italian = store.lookup(chess.Board(ITALIAN))
        assert italian == eval_store.StoredEval(cp_white=40, mate=None, depth=31, best_uci="d2d3")
        assert store.lookup(chess.Board(CASTLE)).best_uci == "e1g1"
        promote = store.lookup(chess.Board(PROMOTE))
        assert (promote.mate, promote.best_uci) == (3, "a7a8q")
        assert store.lookup(chess.Board()) is None  # too shallow: not stored
    finally:
        store.close()


def test_the_same_position_twice_keeps_the_deeper(tmp_path):
    dump = tmp_path / "evals.jsonl"
    dump.write_text(_line(ITALIAN, (22, {"cp": 1, "line": "e1g1"})) + "\n"
                    + _line(ITALIAN, (35, {"cp": 2, "line": "d2d3"})) + "\n", encoding="utf-8")
    counts = build(dump, tmp_path / "evals.bin", tmp=tmp_path)
    assert (counts["kept"], counts["duplicates"]) == (1, 1)
    store = EvalStore(tmp_path / "evals.bin")
    try:
        assert store.lookup(chess.Board(ITALIAN)).depth == 35
    finally:
        store.close()


def test_the_search_finds_every_stored_key_and_no_other(tmp_path):
    rng = random.Random(54_3)
    keys = sorted({rng.getrandbits(64) for _ in range(5000)})
    path = tmp_path / "keys.bin"
    move = chess.Move.from_uci("e2e4")
    with path.open("wb") as target:
        target.write(HEADER.pack(MAGIC, len(keys)))
        for key in keys:
            target.write(pack_record(key, 0, None, 30, move))
    store = EvalStore(path)
    try:
        assert all(store._find(key) == index for index, key in enumerate(keys))
        stored = set(keys)
        absent = [k for k in (rng.getrandbits(64) for _ in range(5000)) if k not in stored]
        assert all(store._find(key) is None for key in [*absent, 0, (1 << 64) - 1] if key not in stored)
    finally:
        store.close()


def test_a_key_collision_is_a_miss(tmp_path):
    board = chess.Board(ITALIAN)
    path = tmp_path / "collision.bin"
    with path.open("wb") as target:  # the Italian's key, with a move that is not legal there
        target.write(HEADER.pack(MAGIC, 1) + pack_record(position_key(board), 0, None, 30, chess.Move.from_uci("a1a8")))
    store = EvalStore(path)
    try:
        assert store.lookup(board) is None
    finally:
        store.close()


def test_a_file_of_another_format_is_refused(tmp_path):
    bad = tmp_path / "bad.bin"
    bad.write_bytes(struct.pack("<8sQ", b"SOMETHNG", 0))
    with pytest.raises(ValueError):
        EvalStore(bad)
    short = tmp_path / "short.bin"
    short.write_bytes(HEADER.pack(MAGIC, 3))  # claims three records, has none
    with pytest.raises(ValueError):
        EvalStore(short)


@pytest.fixture
def base_on(built, monkeypatch):
    """The built base switched on through EVAL_STORE_PATH; the engine counts its calls."""
    output, _ = built
    monkeypatch.setattr(settings, "EVAL_STORE_PATH", str(output))
    eval_store.reset_store()
    calls: list[str] = []

    def engine(board: chess.Board) -> PositionEval:
        calls.append(_key(board.fen()))
        return PositionEval(0, None, None)

    monkeypatch.setattr(move_check, "engine_evaluate", engine)
    monkeypatch.setattr(move_check, "engine_version", lambda: None)
    yield calls
    eval_store.reset_store()


async def test_the_mentor_answers_from_the_base_without_the_engine(base_on):
    italian = await move_check.evaluate_cached(chess.Board(ITALIAN))
    assert italian == PositionEval(40, None, "d2d3")
    mate = await move_check.evaluate_cached(chess.Board(MATE_IN_ONE))
    assert mate == PositionEval(MATE_CP, 1, "a1a8")
    assert base_on == []
    await move_check.evaluate_cached(chess.Board())  # not in the base (too shallow): the engine answers
    assert base_on == [_key(chess.STARTING_FEN)]


def test_the_advice_route_reads_the_base(client, base_on):
    response = client.post("/api/v1/analysis/advice", json={"fen": ITALIAN})
    assert response.status_code == 200, response.text
    assert response.json()["best_move_uci"] == "d2d3"
    assert base_on == []


async def test_the_base_is_closed_during_ones_own_game_with_a_person(
        client, base_on, test_user_1, test_user_2, token_user_1):
    await state_manager.initialize_game(
        game_id=712, white_id=test_user_1.id, black_id=test_user_2.id, base_time_ms=180000, increment_ms=0,
    )
    response = client.post(URL, json={"fen": ITALIAN, "move": "d2d3"},
                           headers={"Authorization": f"Bearer {token_user_1}"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "engine_locked_in_game"


def test_a_missing_file_turns_the_base_off_and_the_engine_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "EVAL_STORE_PATH", str(tmp_path / "absent.bin"))
    eval_store.reset_store()
    try:
        assert eval_store.get_store() is None
        assert move_check.stored_evaluate(chess.Board(ITALIAN)) is None
    finally:
        eval_store.reset_store()


def test_the_base_is_off_by_default():
    assert settings.EVAL_STORE_PATH == ""
    assert eval_store.get_store() is None


# Real lines of the dump (the first 18 thousand of lichess_db_eval.jsonl.zst, 27.12.2026), Black to move: its
# evaluations are White's point of view - Black mating is -1, and Black's worse moves score higher for White.
BLACK_MATES = ('{"fen":"2k1rb1r/ppp3pp/2n5/3B1b2/5P2/2P1BQ2/P2N1P1P/2KR3R b - -","evals":[{"pvs":[{"mate":-1,'
               '"line":"f8a3"}],"knodes":306,"depth":245}]}')
BLACK_CP = ('{"fen":"7r/1p3k2/p1bPR3/5p2/2B2P1p/8/PP4P1/3K4 b - -","evals":[{"pvs":[{"cp":69,'
            '"line":"f7g7 e6e2 h8d8"}],"knodes":4189972,"depth":46}]}')


async def test_the_dump_speaks_from_whites_side_also_when_black_is_to_move(tmp_path, monkeypatch):
    dump = tmp_path / "evals.jsonl"
    dump.write_text(BLACK_MATES + "\n" + BLACK_CP + "\n", encoding="utf-8")
    build(dump, tmp_path / "evals.bin", tmp=tmp_path)
    monkeypatch.setattr(settings, "EVAL_STORE_PATH", str(tmp_path / "evals.bin"))
    eval_store.reset_store()
    try:
        mates = move_check.stored_evaluate(chess.Board("2k1rb1r/ppp3pp/2n5/3B1b2/5P2/2P1BQ2/P2N1P1P/2KR3R b - -"))
        assert mates == PositionEval(-MATE_CP, -1, "f8a3")
        board = chess.Board("2k1rb1r/ppp3pp/2n5/3B1b2/5P2/2P1BQ2/P2N1P1P/2KR3R b - -")
        board.push_uci("f8a3")
        assert board.is_checkmate() and board.turn == chess.WHITE  # Black did mate: -1 is "Black mates in one"
        cp = move_check.stored_evaluate(chess.Board("7r/1p3k2/p1bPR3/5p2/2B2P1p/8/PP4P1/3K4 b - -"))
        assert cp == PositionEval(69, None, "f7g7")
    finally:
        eval_store.reset_store()


async def test_a_move_check_takes_both_evaluations_from_one_source(base_on):
    # The Italian is in the base; the position after 4.d3 is not: both come from the engine, none from the base.
    result = await move_check.check_move(ITALIAN, "d2d3")
    after = chess.Board(ITALIAN)
    after.push_uci("d2d3")
    assert sorted(base_on) == sorted([_key(ITALIAN), _key(after.fen())])
    assert result["available"] is True


async def test_a_move_check_with_both_positions_in_the_base_asks_no_engine(tmp_path, monkeypatch, base_on):
    after = chess.Board(ITALIAN)
    after.push_uci("d2d3")
    dump = tmp_path / "pair.jsonl"
    dump.write_text(_line(ITALIAN, (31, {"cp": 40, "line": "d2d3 f8c5"})) + "\n"
                    + _line(after.fen(), (30, {"cp": 35, "line": "f8c5"})) + "\n", encoding="utf-8")
    build(dump, tmp_path / "pair.bin", tmp=tmp_path)
    monkeypatch.setattr(settings, "EVAL_STORE_PATH", str(tmp_path / "pair.bin"))
    eval_store.reset_store()
    result = await move_check.check_move(ITALIAN, "d2d3")
    assert base_on == []
    assert result["best_move_uci"] == "d2d3" and result["cp_loss"] == 0


def test_a_finished_game_is_never_read_from_the_base(tmp_path, monkeypatch):
    drawn = "8/8/8/8/8/5B2/8/K6k w - - 0 1"  # king and bishop against king: insufficient material, the game is over
    dump = tmp_path / "drawn.jsonl"
    dump.write_text(_line(drawn, (40, {"cp": 500, "line": "f3e4"})) + "\n", encoding="utf-8")
    build(dump, tmp_path / "drawn.bin", tmp=tmp_path)
    monkeypatch.setattr(settings, "EVAL_STORE_PATH", str(tmp_path / "drawn.bin"))
    eval_store.reset_store()
    try:
        assert eval_store.get_store().lookup(chess.Board(drawn)) is not None  # stored...
        assert move_check.stored_evaluate(chess.Board(drawn)) is None  # ...but a finished game is scored as before
    finally:
        eval_store.reset_store()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot rename over a mapped file; production is Linux")
def test_a_rebuild_replaces_the_file_whole_and_a_mapped_reader_keeps_the_old_one(tmp_path):
    first = tmp_path / "one.jsonl"
    first.write_text(_line(ITALIAN, (31, {"cp": 40, "line": "d2d3"})) + "\n", encoding="utf-8")
    output = tmp_path / "evals.bin"
    build(first, output, tmp=tmp_path)
    old = EvalStore(output)
    second = tmp_path / "two.jsonl"
    second.write_text(_line(CASTLE, (25, {"cp": 0, "line": "e1g1"})) + "\n", encoding="utf-8")
    build(second, output, tmp=tmp_path)
    try:
        assert old.lookup(chess.Board(ITALIAN)).cp_white == 40  # the mapped old file is untouched
        new = EvalStore(output)
        assert new.lookup(chess.Board(ITALIAN)) is None and new.lookup(chess.Board(CASTLE)) is not None
        new.close()
        assert not (tmp_path / "evals.bin.partial").exists()
    finally:
        old.close()


@pytest.mark.parametrize("pv", [{"line": "e2e4"}, {"mate": "soon", "line": "e2e4"}, {"cp": None, "line": "e2e4"},
                                {"cp": float("inf"), "line": "e2e4"}])
def test_a_line_with_a_broken_variation_is_skipped_not_fatal(tmp_path, pv):
    """Cold audit 27.12 (task 39.198): one such line used to end a build of hours with a KeyError."""
    good = _line(ITALIAN, (40, {"cp": 15, "line": "e1g1"}))
    dump = tmp_path / "evals.jsonl"
    dump.write_text(_line(chess.STARTING_FEN, (40, pv)) + "\n" + good + "\n", encoding="utf-8")
    counts = build(dump, tmp_path / "evals.bin", tmp=tmp_path)
    assert (counts["read"], counts["kept"], counts["skipped"]) == (2, 1, 1)


def test_positions_sharing_a_polyglot_hash_do_not_displace_each_other(tmp_path, monkeypatch):
    """Task 54.10: the lichess cloud holds positions crafted to share the polyglot hash of the start position and of
    1.e4, searched deeper than the real ones; with polyglot keys the builder kept them and dropped the real records.
    Every position is made to collide here: both must survive the build and be found."""
    import chess.polyglot

    monkeypatch.setattr(chess.polyglot, "zobrist_hash", lambda board, *args, **kwargs: 0x463B96181691FC9C)
    dump = tmp_path / "evals.jsonl"
    dump.write_text(_line(ITALIAN, (31, {"cp": 40, "line": "d2d3"})) + "\n"
                    + _line(CASTLE, (40, {"cp": 5, "line": "e1g1"})) + "\n", encoding="utf-8")
    counts = build(dump, tmp_path / "evals.bin", tmp=tmp_path, min_depth=20)
    assert (counts["kept"], counts["duplicates"]) == (2, 0)
    store = EvalStore(tmp_path / "evals.bin")
    try:
        assert store.lookup(chess.Board(ITALIAN)).best_uci == "d2d3"
        assert store.lookup(chess.Board(CASTLE)).best_uci == "e1g1"
    finally:
        store.close()


def test_the_key_ignores_move_counters_and_an_en_passant_square_no_pawn_can_use():
    italian = chess.Board(ITALIAN)
    assert position_key(italian) == position_key(chess.Board(ITALIAN.replace(" 4 4", " 0 17")))
    black_to_move = chess.Board(ITALIAN.replace(" w ", " b "))
    assert position_key(black_to_move) != position_key(italian)
    no_castling = chess.Board(ITALIAN.replace("KQkq", "kq"))
    assert position_key(no_castling) != position_key(italian)
    # After ...d5 the e5 pawn may take en passant only if it is not pinned: here the rook on e8 pins it to the king on e1,
    # so the dump writes no en-passant square - the FEN with d6 and the FEN without it are one position and one key.
    pinned = "4r1k1/8/8/3pP3/8/8/8/4K3 w - d6 0 2"
    assert not chess.Board(pinned).has_legal_en_passant()
    assert position_key(chess.Board(pinned)) == position_key(chess.Board(pinned.replace(" d6 ", " - ")))
    free = "6k1/8/8/3pP3/8/8/8/4K3 w - d6 0 2"
    assert chess.Board(free).has_legal_en_passant()
    assert position_key(chess.Board(free)) != position_key(chess.Board(free.replace(" d6 ", " - ")))


def test_a_file_of_the_polyglot_format_is_refused(tmp_path):
    """A base built before task 54.10 (MAGIC RGEVAL01) holds polyglot keys: read with the new keys it would miss
    everything or hit by chance, so it is refused and the engine answers until the base is rebuilt."""
    old = tmp_path / "old.bin"
    old.write_bytes(struct.pack("<8sQ", b"RGEVAL01", 0))
    with pytest.raises(ValueError):
        EvalStore(old)


def test_castling_rights_the_placement_no_longer_allows_and_a_chess960_board_do_not_change_the_key():
    no_h1_rook = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBN1 w KQkq - 0 1"
    assert position_key(chess.Board(no_h1_rook)) == position_key(chess.Board(no_h1_rook.replace("KQkq", "Qkq")))
    assert position_key(chess.Board(chess960=True)) == position_key(chess.Board())
