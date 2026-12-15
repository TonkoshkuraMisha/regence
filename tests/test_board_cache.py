"""
The board cache of process_move (task 39.47): each move used to replay the whole game on the event loop; the board
after a move is kept, and the next move of the game copies it instead. A hit must give exactly what a replay gives -
the same move data, repetitions still detected - and a caller must never change a cached board.
"""
import pytest

from src.services import game_engine
from src.services.game_engine import BoardCache, engine


@pytest.fixture(autouse=True)
def empty_cache():
    game_engine.board_cache.clear()
    yield
    game_engine.board_cache.clear()


def _play(moves: list[str]) -> list[dict]:
    """Plays the moves through process_move the way game_state chains them (fen, pgn and moves_uci of the last one)."""
    fen, pgn, history = game_engine.STARTING_FEN, "", None
    out = []
    for move in moves:
        ok, data = engine.process_move(fen, move, pgn, moves_uci=history)
        assert ok and data
        out.append(data)
        fen, pgn, history = data["new_fen"], data["new_pgn"], data["new_moves_uci"]
    return out


KNIGHTS = ["g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1", "f6g8"]


def test_the_next_move_copies_the_cached_board_instead_of_replaying(monkeypatch):
    first = _play(["e2e4", "e7e5"])
    replays: list[str] = []
    real = game_engine.restore_board
    monkeypatch.setattr(game_engine, "restore_board", lambda *a, **k: replays.append("x") or real(*a, **k))
    ok, data = engine.process_move(first[-1]["new_fen"], "g1f3", first[-1]["new_pgn"],
                                   moves_uci=first[-1]["new_moves_uci"])
    assert ok and data and replays == []
    game_engine.board_cache.clear()
    ok, replayed = engine.process_move(first[-1]["new_fen"], "g1f3", first[-1]["new_pgn"],
                                       moves_uci=first[-1]["new_moves_uci"])
    assert replays == ["x"] and replayed == data       # a hit gives exactly what a replay gives


def test_repetition_is_still_found_through_cached_boards():
    played = _play(KNIGHTS)
    assert played[-1]["is_game_over"] and played[-1]["termination"] == "repetition"


def test_one_board_per_game_however_long_it_is():
    """Review of #1139: an entry per half-move crowded the live boards out; a taken board leaves the cache."""
    _play(["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6"])
    assert len(game_engine.board_cache) == 1


def test_taking_a_board_removes_it():
    cache = BoardCache(size=4)
    board = game_engine.board_from_start_fen(None)
    board.push_uci("e2e4")
    key = ("", "e2e4", game_engine.fen_of(board))
    cache.put(key, board)
    assert cache.take(key) is board
    assert cache.take(key) is None and len(cache) == 0


def test_the_least_recently_used_board_is_evicted():
    cache = BoardCache(size=2)
    boards = {name: game_engine.board_from_start_fen(None) for name in "abc"}
    cache.put(("", "a", "fa"), boards["a"])
    cache.put(("", "b", "fb"), boards["b"])
    cache.put(("", "c", "fc"), boards["c"])
    assert cache.take(("", "a", "fa")) is None
    assert cache.take(("", "b", "fb")) is boards["b"] and cache.take(("", "c", "fc")) is boards["c"]


def _replayed(moves: list[str], start: str, pgn: str) -> list[dict]:
    """The same moves with the cache emptied before each: every one replays."""
    fen, history, out = start, "", []
    for move in moves:
        game_engine.board_cache.clear()
        ok, data = engine.process_move(fen, move, pgn, moves_uci=history)
        assert ok and data
        out.append(data)
        fen, pgn, history = data["new_fen"], data["new_pgn"], data["new_moves_uci"]
    return out


def test_a_game_from_a_position_gets_the_same_moves_from_the_cache_as_from_a_replay():
    """The start position is part of the key, and a game from a [FEN] header hits the cache and matches a replay."""
    start = "4k3/8/8/8/8/8/8/R3K3 w Q - 0 1"
    header = f'[SetUp "1"]\n[FEN "{start}"]'
    moves = ["a1a2", "e8d8", "a2a3", "d8e8", "a3a4"]
    replayed = _replayed(moves, start, header)
    fen, pgn, history, cached = start, header, "", []
    for move in moves:
        ok, data = engine.process_move(fen, move, pgn, moves_uci=history)
        assert ok and data
        cached.append(data)
        fen, pgn, history = data["new_fen"], data["new_pgn"], data["new_moves_uci"]
    assert cached == replayed
    assert game_engine.board_cache.take(("", history, fen)) is None          # never under the ordinary start
    assert game_engine.board_cache.take((start, history, fen)) is not None


def test_a_list_that_does_not_lead_to_the_position_is_never_cached():
    """restore_board falls back to the bare FEN for such a state: that board is not kept for the next move."""
    first = _play(["e2e4", "e7e5"])[-1]
    game_engine.board_cache.clear()
    ok, data = engine.process_move(first["new_fen"], "g1f3", first["new_pgn"], moves_uci="d2d4 d7d5")
    assert ok and data
    assert len(game_engine.board_cache) == 0
