"""
The mentor works off the event loop (task 45.18, D-9 of the second cold pass): its motif detector (SEE, legal-move loops)
and the position replay of /analysis/position (up to a thousand moves) ran on the event loop, so one heavy request froze
every other request and game of the process meanwhile. Each runs in a worker thread now.

The services are called directly from an async test: the event loop of the test is the main thread, so "ran on the main
thread" means "ran on the event loop". (Through the synchronous TestClient the app runs in a portal thread, and a check
against the main thread would pass even for code on the loop - the independent review of #746.)
"""

import threading

import pytest

from src.services import analysis_service, move_check
from src.services.move_check import PositionEval

FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


@pytest.fixture
def threads(monkeypatch):
    """Wraps the CPU functions of the mentor: each call records whether it ran on the event loop's thread."""
    seen: dict[str, bool] = {}

    def spy(module, name):
        real = getattr(module, name)

        def wrapped(*args, **kwargs):
            seen[name] = threading.current_thread() is threading.main_thread()
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, wrapped)

    for name in ("comment_for_move", "advice_for_position", "hint_for_position"):
        spy(move_check, name)
    spy(analysis_service, "_replay_moves")

    async def evaluation(board, **kwargs):  # kwargs: use_base (task 54.3)
        return PositionEval(cp_white=20, mate=None, best_uci="f1c4")

    monkeypatch.setattr(move_check, "evaluate_cached", evaluation)
    return seen


async def test_the_mentor_and_the_replay_run_off_the_event_loop(threads, monkeypatch):
    assert threading.current_thread() is threading.main_thread()       # the loop of this test
    monkeypatch.setattr(analysis_service, "resolve_stockfish_path", lambda *a, **k: None)
    assert (await move_check.check_move(FEN, "f1b5"))["available"] is True
    await move_check.advise(FEN)
    await move_check.hint(FEN, 1)
    await analysis_service.analysis_service.analyze_position(None, ["e4", "e5", "Nf3"])  # type: ignore[arg-type]
    assert threads == {"comment_for_move": False, "advice_for_position": False, "hint_for_position": False,
                       "_replay_moves": False}
