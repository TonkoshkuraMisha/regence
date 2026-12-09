"""
The mentor works off the event loop (task 45.18, D-9 of the second cold pass): its motif detector (SEE, legal-move loops)
and the position replay of /analysis/position (up to a thousand moves) ran on the event loop, so one heavy request froze
every other request and game of the process meanwhile. Each runs in a worker thread now; these tests record the thread.
"""

import threading

import pytest

from src.services import analysis_service, move_check
from src.services.move_check import PositionEval

API = "/api/v1/analysis"
FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


@pytest.fixture
def on_main_thread(monkeypatch):
    """Wraps the CPU functions of the mentor: each call records whether it ran on the main (event loop) thread."""
    seen: list[str] = []

    def spy(module, name):
        real = getattr(module, name)

        def wrapped(*args, **kwargs):
            seen.append(f"{name}:{threading.current_thread() is threading.main_thread()}")
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, wrapped)

    for name in ("comment_for_move", "advice_for_position", "hint_for_position"):
        spy(move_check, name)
    spy(analysis_service, "_replay_moves")

    async def evaluation(board):
        return PositionEval(cp_white=20, mate=None, best_uci="f1c4")

    monkeypatch.setattr(move_check, "evaluate_cached", evaluation)
    return seen


def test_the_mentor_and_the_replay_run_off_the_event_loop(client, on_main_thread):
    assert client.post(f"{API}/check-move", json={"fen": FEN, "move": "f1b5"}).status_code == 200
    assert client.post(f"{API}/advice", json={"fen": FEN}).status_code == 200
    assert client.post(f"{API}/hint", json={"fen": FEN, "step": 1}).status_code == 200
    assert client.post(f"{API}/position", json={"moves": ["e4", "e5", "Nf3"]}).status_code == 200
    assert sorted(on_main_thread) == ["_replay_moves:False", "advice_for_position:False", "comment_for_move:False",
                                      "hint_for_position:False"]
