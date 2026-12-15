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


def test_a_caller_never_changes_the_cached_board():
    cache = BoardCache(size=4)
    board = game_engine.board_from_start_fen(None)
    board.push_uci("e2e4")
    key = ("", "e2e4", game_engine.fen_of(board))
    cache.put(key, board)
    copy = cache.get(key)
    assert copy is not None
    copy.push_uci("e7e5")
    again = cache.get(key)
    assert again is not None and [m.uci() for m in again.move_stack] == ["e2e4"]


def test_the_least_recently_used_board_is_evicted():
    cache = BoardCache(size=2)
    boards = {name: game_engine.board_from_start_fen(None) for name in "abc"}
    cache.put(("", "a", "fa"), boards["a"])
    cache.put(("", "b", "fb"), boards["b"])
    assert cache.get(("", "a", "fa")) is not None          # a is used: b is now the oldest
    cache.put(("", "c", "fc"), boards["c"])
    assert cache.get(("", "b", "fb")) is None
    assert cache.get(("", "a", "fa")) is not None and cache.get(("", "c", "fc")) is not None


def test_a_game_from_a_position_never_takes_a_board_of_another_start():
    """The start position is part of the key: the same moves and position from another setup are another game."""
    start = "4k3/8/8/8/8/8/8/R3K3 w Q - 0 1"
    pgn = f'[SetUp "1"]\n[FEN "{start}"]'
    ok, data = engine.process_move(start, "a1a2", pgn, moves_uci="")
    assert ok and data
    key_start = game_engine._pgn_start_fen(data["new_pgn"])
    assert key_start == start
    assert game_engine.board_cache.get(("", data["new_moves_uci"], data["new_fen"])) is None
    assert game_engine.board_cache.get((start, data["new_moves_uci"], data["new_fen"])) is not None
