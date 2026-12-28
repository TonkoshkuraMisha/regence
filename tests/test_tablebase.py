# --- FILE: tests/test_tablebase.py ---
"""
Endgame tablebases (task 14.4): the tablebase answer, the defender's best move, cache, errors, the fair-play rule; the fallback
engine answer when the tablebase server is unavailable (the engine pool is replaced - the binary is not used in CI).
"""

from contextlib import contextmanager

import chess
import chess.engine
import httpx
import pytest

from src.services import tablebase
from src.services.engine_pool import EngineBusyError
from src.services.game_state import state_manager

API = "/api/v1/analysis/tablebase"
KQK = "8/8/8/4k3/8/8/8/KQ6 w - - 0 1"
LICHESS_ANSWER = {
    "category": "win", "dtm": 17, "dtz": 17,
    "moves": [{"uci": "b1f1", "category": "loss", "dtm": -16, "dtz": -16}, {"uci": "b1b5", "category": "loss", "dtm": -18}],
}


@pytest.fixture
def lichess(monkeypatch):
    calls: list[str] = []

    async def fake(fen: str) -> dict:
        calls.append(fen)
        return LICHESS_ANSWER

    monkeypatch.setattr(tablebase, "_fetch", fake)
    return calls


def test_probe_returns_result_and_best_move(client, lichess):
    body = client.post(API, json={"fen": KQK}).json()
    assert body == {"category": "win", "dtm": 17, "dtz": 17,
                    "best": {"uci": "b1f1", "san": "Qf1", "category": "loss", "dtm": -16, "dtz": -16},
                    "source": "tablebase"}


def test_answers_are_cached(client, lichess):
    client.post(API, json={"fen": KQK})
    client.post(API, json={"fen": KQK})
    assert lichess == [KQK]


def test_too_many_pieces_and_bad_fen(client, lichess):
    start = client.post(API, json={"fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"})
    assert start.status_code == 400 and start.json()["detail"]["code"] == "tablebase_too_many_pieces"
    assert client.post(API, json={"fen": "8/8/8/8/8/8/8/8 w - - 0 1"}).status_code == 400
    assert lichess == []


@pytest.fixture
def tables_down(monkeypatch):
    async def down(fen: str) -> dict:
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(tablebase, "_fetch", down)


class _FakeEngine:
    """Stub engine: the evaluation and the main line are the ones set by the test."""

    def __init__(self, score: chess.engine.Score, pv: list[str]):
        self.score, self.pv, self.limits = score, pv, []

    def analyse(self, board, limit):
        self.limits.append(limit)
        return {"score": chess.engine.PovScore(self.score, board.turn), "pv": [chess.Move.from_uci(m) for m in self.pv]}


def _engine(monkeypatch, engine=None, busy=False):
    class Pool:
        @contextmanager
        def acquire(self):
            if busy:
                raise EngineBusyError("busy")
            yield engine

    monkeypatch.setattr(tablebase, "resolve_stockfish_path", lambda: "stockfish")
    monkeypatch.setattr(tablebase, "get_engine_pool", lambda path: Pool())


def test_engine_answers_when_tables_are_down(client, tables_down, monkeypatch):
    engine = _FakeEngine(chess.engine.Mate(9), ["b1b5"])
    _engine(monkeypatch, engine)
    response = client.post(API, json={"fen": KQK})
    assert response.status_code == 200
    assert response.json() == {"category": "win", "dtm": None, "dtz": None, "source": "engine",
                               "best": {"uci": "b1b5", "san": "Qb5+", "category": None, "dtm": None, "dtz": None}}
    assert engine.limits == [chess.engine.Limit(depth=tablebase.FALLBACK_DEPTH, time=tablebase.FALLBACK_TIME_S)]


def test_engine_answer_is_not_cached(client, tables_down, monkeypatch, lichess):
    _engine(monkeypatch, _FakeEngine(chess.engine.Mate(9), ["b1b5"]))
    monkeypatch.setattr(tablebase, "_fetch", _down_once(lichess))
    assert client.post(API, json={"fen": KQK}).json()["source"] == "engine"
    assert client.post(API, json={"fen": KQK}).json()["source"] == "tablebase"


def _down_once(calls: list[str]):
    """The first tablebase request fails with a timeout, the following ones get a tablebase answer."""

    async def fetch(fen: str) -> dict:
        calls.append(fen)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow")
        return LICHESS_ANSWER

    return fetch


def test_no_engine_either_is_503(client, tables_down, monkeypatch):
    monkeypatch.setattr(tablebase, "resolve_stockfish_path", lambda: None)
    response = client.post(API, json={"fen": KQK})
    assert response.status_code == 503 and response.json()["detail"]["code"] == "tablebase_unavailable"


def test_busy_engine_is_503_engine_busy(client, tables_down, monkeypatch):
    _engine(monkeypatch, busy=True)
    response = client.post(API, json={"fen": KQK})
    assert response.status_code == 503 and response.json()["detail"]["code"] == "engine_busy"


@pytest.mark.parametrize(("score", "category"), [
    (chess.engine.Mate(3), "win"), (chess.engine.Mate(-2), "loss"), (chess.engine.Mate(0), "loss"),
    (chess.engine.Cp(tablebase.ENGINE_WIN_CP), "win"), (chess.engine.Cp(-tablebase.ENGINE_WIN_CP), "loss"),
    (chess.engine.Cp(tablebase.ENGINE_DRAW_CP), "draw"), (chess.engine.Cp(0), "draw"),
    (chess.engine.Cp(tablebase.ENGINE_DRAW_CP + 1), "maybe-win"), (chess.engine.Cp(-200), "maybe-loss"),
])
def test_engine_category_thresholds(score, category):
    assert tablebase.engine_category(score) == category


async def test_closed_during_a_game_with_a_person(client, lichess, test_user_1, test_user_2, token_user_1):
    await state_manager.initialize_game(
        game_id=614, white_id=test_user_1.id, black_id=test_user_2.id, base_time_ms=180000, increment_ms=0,
    )
    response = client.post(API, json={"fen": KQK}, headers={"Authorization": f"Bearer {token_user_1}"})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "engine_locked_in_game"


def test_the_answer_cache_is_bounded_and_never_in_redis(client, lichess, monkeypatch):
    """Task 39.202: every position a player sent stayed in Redis for 30 days, so a script sending new endgame positions
    could fill it. The cache is the process's own, at most CACHE_MAX_ENTRIES positions, least recently used out first."""
    from src.db import redis as redis_module

    monkeypatch.setattr(tablebase, "CACHE_MAX_ENTRIES", 2)
    positions = [KQK, "8/8/8/4k3/8/8/8/KR6 w - - 0 1", "8/8/8/4k3/8/8/8/K1Q5 w - - 0 1"]
    for fen in positions:
        assert client.post(API, json={"fen": fen}).status_code == 200
    assert len(tablebase._CACHE) == 2
    assert not [key for key in redis_module.redis_client.kv if key.startswith("tablebase:")]
    client.post(API, json={"fen": positions[-1]})                    # still cached
    client.post(API, json={"fen": KQK})                              # dropped: asked again
    assert lichess == [*positions, KQK]


def test_a_trainer_played_at_blitz_speed_is_not_refused(client, lichess, token_user_1, freeze_rate_limit_window):
    """Task 48.44: the endgame and mating trainers ask the tablebases once per move of the player. On 28.12.2026 a king
    and pawn ending played fast made 31 moves in one minute and was refused at the analysis limit of 30 - the trainer
    has its own limit above any human pace, while the analysis limit stays as it was."""
    from src.core.config import settings

    moves = 2 * settings.RATE_LIMIT_POSITION_ANALYSIS
    headers = {"Authorization": f"Bearer {token_user_1}"}
    codes = {client.post(API, json={"fen": KQK}, headers=headers).status_code for _ in range(moves)}
    assert codes == {200}
    codes = [client.post(API, json={"fen": KQK}, headers=headers).status_code
             for _ in range(settings.RATE_LIMIT_TABLEBASE - moves + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}       # a limit still holds, at the trainer's own number


def test_a_guest_trainer_has_its_own_lower_limit(client, lichess, freeze_rate_limit_window):
    from src.core.config import settings

    codes = [client.post(API, json={"fen": KQK}).status_code for _ in range(settings.RATE_LIMIT_TABLEBASE_GUEST + 1)]
    assert set(codes[:-1]) == {200} and codes[-1] == 429
    assert settings.RATE_LIMIT_TABLEBASE_GUEST > settings.RATE_LIMIT_POSITION_ANALYSIS
