"""Position evaluation and the dispute queue in move_check: finished games, mocked engine pool, Redis cache, its failures."""

import json

import chess
import chess.engine
import pytest

from src.core.errors import DomainValueError
from src.db import redis as redis_module
from src.services import move_check
from src.services.engine_pool import EngineUnavailableError
from src.services.move_check import PositionEval

START = chess.Board()
MATE_FEN = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"  # White is mated (the "Fool's mate")
STALEMATE_FEN = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"


FAKE_VERSION = "FakeFish 1.0"


class FakeEngine:
    """Engine stub: returns a preset analyse reply, without Stockfish."""

    id = {"name": FAKE_VERSION}

    def __init__(self, info):
        self.info = info

    def analyse(self, board, limit):
        return self.info


class FakePool:
    def __init__(self, info):
        self.info = info

    def acquire(self):
        engine = FakeEngine(self.info)

        class Ctx:
            def __enter__(self_inner):
                return engine

            def __exit__(self_inner, *exc):
                return False

        return Ctx()


def _use_pool(monkeypatch, info):
    monkeypatch.setattr(move_check, "resolve_stockfish_path", lambda *a, **k: "stockfish")
    monkeypatch.setattr(move_check, "get_engine_pool", lambda path: FakePool(info))


def test_finished_games_are_evaluated_without_engine(monkeypatch):
    monkeypatch.setattr(move_check, "resolve_stockfish_path", lambda *a, **k: pytest.fail("the engine is not needed"))
    mated = move_check.engine_evaluate(chess.Board(MATE_FEN))
    assert mated == PositionEval(-move_check.MATE_CP, 0, None)  # White is mated: the evaluation is against White
    assert move_check.engine_evaluate(chess.Board(STALEMATE_FEN)) == PositionEval(0, None, None)


def test_no_engine_means_no_evaluation(monkeypatch):
    monkeypatch.setattr(move_check, "resolve_stockfish_path", lambda *a, **k: None)
    assert move_check.engine_evaluate(START) is None


def test_engine_info_is_converted_to_white_point_of_view(monkeypatch):
    score = chess.engine.PovScore(chess.engine.Cp(35), chess.WHITE)
    _use_pool(monkeypatch, {"score": score, "pv": [chess.Move.from_uci("e2e4")]})
    assert move_check.engine_evaluate(START) == PositionEval(35, None, "e2e4")
    # A list reply (multipv) is read from the first line; mate in 2 for Black; no line means no best move.
    mate = chess.engine.PovScore(chess.engine.Mate(-2), chess.WHITE)
    _use_pool(monkeypatch, [{"score": mate}])
    result = move_check.engine_evaluate(START)
    assert (result.mate, result.best_uci) == (-2, None) and result.cp_white < 0


@pytest.fixture
def known_engine(monkeypatch):
    monkeypatch.setattr(move_check, "engine_version", lambda: FAKE_VERSION)


async def test_cache_hit_miss_and_store(monkeypatch, known_engine):
    calls = []

    def fake(board):
        calls.append(1)
        return PositionEval(10, None, "e2e4")

    monkeypatch.setattr(move_check, "engine_evaluate", fake)
    first = await move_check.evaluate_cached(START)
    second = await move_check.evaluate_cached(START)  # from the cache: the engine is not called a second time
    assert first == second == PositionEval(10, None, "e2e4") and len(calls) == 1


async def test_unavailable_engine_is_not_cached(monkeypatch, known_engine):
    def busy(board):
        raise EngineUnavailableError("pool busy")

    monkeypatch.setattr(move_check, "engine_evaluate", busy)
    assert await move_check.evaluate_cached(START) is None
    assert await redis_module.redis_client.get(move_check._cache_key(START, FAKE_VERSION)) is None


async def test_broken_redis_does_not_break_evaluation(monkeypatch, known_engine):
    class BrokenRedis:
        async def get(self, *a, **k):
            raise ConnectionError("no connection")

        async def set(self, *a, **k):
            raise ConnectionError("no connection")

    monkeypatch.setattr(redis_module, "redis_client", BrokenRedis())
    monkeypatch.setattr(move_check, "engine_evaluate", lambda board: PositionEval(5, None, None))
    assert await move_check.evaluate_cached(START) == PositionEval(5, None, None)


async def test_record_dispute_validates_and_stores():
    fen = START.fen()
    with pytest.raises(DomainValueError):
        await move_check.record_dispute(fen, "not-a-move", 100, None)
    with pytest.raises(DomainValueError):
        await move_check.record_dispute(fen, "e2e5", 100, None)  # no legal move
    await move_check.record_dispute(fen, "e2e4", 120, 7, now=lambda: 1_798_000_000.9)
    assert await redis_module.redis_client.llen(move_check.DISPUTES_KEY) == 1
    # The time comes from the injected source (task 39.252), not the machine's clock.
    entry = json.loads((await redis_module.redis_client.lrange(move_check.DISPUTES_KEY, 0, 0))[0])
    assert (entry["move"], entry["cp_loss"], entry["user_id"], entry["at"]) == ("e2e4", 120, 7, 1_798_000_000)


def test_the_engine_version_is_learned_from_the_running_engine(monkeypatch):
    monkeypatch.setattr(move_check, "_ENGINE_VERSIONS", {})
    _use_pool(monkeypatch, {"score": chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE)})
    assert move_check.engine_version() is None
    move_check.engine_evaluate(START)
    assert move_check.engine_version() == FAKE_VERSION


def test_an_engine_upgrade_does_not_share_cached_evaluations():
    old, new = move_check._cache_key(START, "Stockfish 17"), move_check._cache_key(START, "Stockfish 18")
    assert old != new and old.startswith("engine:eval:Stockfish_17:") and new.startswith("engine:eval:Stockfish_18:")


async def test_unknown_engine_version_skips_the_cache_but_still_evaluates(monkeypatch):
    monkeypatch.setattr(move_check, "engine_version", lambda: None)
    monkeypatch.setattr(move_check, "engine_evaluate", lambda board: PositionEval(5, None, None))

    async def no_cache(*args, **kwargs):
        pytest.fail("without a known engine version the cache is not touched")

    monkeypatch.setattr(redis_module.redis_client, "get", no_cache)
    monkeypatch.setattr(redis_module.redis_client, "set", no_cache)
    assert await move_check.evaluate_cached(START) == PositionEval(5, None, None)


def test_an_evaluation_cut_short_by_the_time_limit_is_marked_shallow(monkeypatch):
    """TD-37: depth 12 or 0.15 s - on a starved CPU the time wins; a mate found earlier is still a full answer."""
    score = chess.engine.PovScore(chess.engine.Cp(35), chess.WHITE)
    _use_pool(monkeypatch, {"score": score, "pv": [chess.Move.from_uci("e2e4")], "depth": 7})
    assert move_check.engine_evaluate(START).shallow is True
    _use_pool(monkeypatch, {"score": score, "pv": [chess.Move.from_uci("e2e4")], "depth": move_check.ENGINE_DEPTH})
    assert move_check.engine_evaluate(START).shallow is False
    mate = chess.engine.PovScore(chess.engine.Mate(3), chess.WHITE)
    _use_pool(monkeypatch, {"score": mate, "pv": [chess.Move.from_uci("e2e4")], "depth": 5})
    assert move_check.engine_evaluate(START).shallow is False


async def test_a_shallow_evaluation_is_used_but_never_cached(monkeypatch, known_engine):
    """TD-37: it was cached for CACHE_TTL_S under a key naming ENGINE_DEPTH and served to every caller."""
    calls = []

    def shallow(board):
        calls.append(1)
        return PositionEval(10, None, "e2e4", shallow=True)

    monkeypatch.setattr(move_check, "engine_evaluate", shallow)
    assert await move_check.evaluate_cached(START) == PositionEval(10, None, "e2e4")
    assert await redis_module.redis_client.get(move_check._cache_key(START, FAKE_VERSION)) is None
    await move_check.evaluate_cached(START)
    assert len(calls) == 2  # computed again: nothing shallow was kept


async def test_a_cached_evaluation_carries_no_shallow_flag(monkeypatch, known_engine):
    monkeypatch.setattr(move_check, "engine_evaluate", lambda board: PositionEval(10, None, "e2e4"))
    await move_check.evaluate_cached(START)
    stored = json.loads(await redis_module.redis_client.get(move_check._cache_key(START, FAKE_VERSION)))
    assert stored == {"cp_white": 10, "mate": None, "best_uci": "e2e4"}  # the format entries already in Redis have
