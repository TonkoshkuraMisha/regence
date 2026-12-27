# --- FILE: tests/test_engine_pool.py ---
"""
Stockfish process pool (src/services/engine_pool.py) on fake engines: startup, return to the pool, failures,
option configuration, EngineLease rental and the pool registry. The real binary is not used.
"""

import chess.engine
import pytest

from src.services import engine_pool
from src.services.engine_pool import (
    EngineBusyError,
    EngineLease,
    EnginePool,
    EngineUnavailableError,
    close_all_engine_pools,
    get_engine_pool,
)


class FakeOption:
    def __init__(self, type_, min_=None, max_=None):
        self.type, self.min, self.max = type_, min_, max_


class FakeReturncode:
    def __init__(self, done):
        self._done = done

    def done(self):
        return self._done


class FakeEngine:
    """A SimpleEngine lookalike: options, configuration, shutdown."""

    def __init__(self, alive=True, quit_fails=False, close_fails=False):
        self.options = {"Skill Level": FakeOption("spin", 0, 20), "UCI_Elo": FakeOption("spin", 1320, 3190)}
        self.configured: list[dict] = []
        self.protocol = type("P", (), {"returncode": FakeReturncode(not alive)})()
        self.quit_fails, self.close_fails = quit_fails, close_fails
        self.quit_called = self.close_called = False

    def configure(self, opts):
        self.configured.append(opts)

    def quit(self):
        self.quit_called = True
        if self.quit_fails:
            raise RuntimeError("quit")

    def close(self):
        self.close_called = True
        if self.close_fails:
            raise RuntimeError("close")


@pytest.fixture
def pool(monkeypatch):
    p = EnginePool("fake-stockfish", size=1, acquire_timeout_s=0.05)
    spawned: list[FakeEngine] = []

    def spawn():
        e = FakeEngine()
        spawned.append(e)
        return e

    monkeypatch.setattr(p, "_spawn", spawn)
    p.spawned = spawned  # type: ignore[attr-defined]
    return p


def test_spawn_errors(monkeypatch, tmp_path):
    missing = EnginePool(str(tmp_path / "nope"), 1, 0.1)
    with pytest.raises(EngineUnavailableError):
        missing._spawn()

    exe = tmp_path / "sf"
    exe.write_text("x")
    p = EnginePool(str(exe), 1, 0.1)

    def boom(path):
        raise OSError("bad binary")

    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", staticmethod(boom))
    with pytest.raises(EngineUnavailableError, match="Cannot start"):
        p._spawn()

    sentinel = FakeEngine()
    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", staticmethod(lambda path: sentinel))
    assert p._spawn() is sentinel


def test_quit_falls_back_to_close_and_logs_a_failed_close(caplog):
    both_fail = FakeEngine(quit_fails=True, close_fails=True)
    EnginePool._quit(both_fail)  # type: ignore[arg-type]
    assert both_fail.quit_called and both_fail.close_called
    assert "Stockfish close failed after a failed quit" in caplog.text
    only_quit_fails = FakeEngine(quit_fails=True)
    EnginePool._quit(only_quit_fails)  # type: ignore[arg-type]
    assert only_quit_fails.close_called


def test_is_alive_handles_broken_engine():
    assert EnginePool._is_alive(FakeEngine(alive=True)) is True  # type: ignore[arg-type]
    assert EnginePool._is_alive(FakeEngine(alive=False)) is False  # type: ignore[arg-type]
    assert EnginePool._is_alive(object()) is False  # type: ignore[arg-type]


def test_configure_clamps_numeric_and_skips_unknown():
    e = FakeEngine()
    EnginePool._configure(e, {"UCI_Elo": 800, "Unknown": 1, "Skill Level": 99.0})  # type: ignore[arg-type]
    assert e.configured == [{"Skill Level": 20, "UCI_Elo": 1320}]
    e2 = FakeEngine()
    e2.options = {}
    EnginePool._configure(e2, {"Skill Level": 3})  # type: ignore[arg-type]
    assert e2.configured == []  # nothing to configure


def test_engine_is_reused_after_healthy_release(pool):
    with pool.acquire() as first:
        pass
    with pool.acquire() as second:
        pass
    assert first is second and len(pool.spawned) == 1


def test_busy_pool_raises(pool):
    with pool.acquire():
        with pytest.raises(EngineBusyError), pool.acquire():
            pass
        with pytest.raises(EngineBusyError), pool.acquire(timeout_s=0.01):
            pass


def test_engine_error_discards_engine(pool):
    with pytest.raises(chess.engine.EngineError), pool.acquire():
        raise chess.engine.EngineError("protocol")
    assert pool.spawned[0].close_called  # a broken engine is killed, not asked to quit
    with pool.acquire() as fresh:
        pass
    assert fresh is not pool.spawned[0]


def test_dead_engine_is_not_returned_to_pool(pool):
    with pool.acquire() as e:
        e.protocol.returncode = FakeReturncode(True)
    assert e.quit_called


def test_close_pool_quits_idle_and_forbids_acquire(pool):
    with pool.acquire() as e:
        pass
    pool.close()
    assert e.quit_called
    with pytest.raises(EngineUnavailableError, match="closed"), pool.acquire():
        pass


def test_engine_returned_to_closed_pool_is_quit(pool):
    with pool.acquire() as e:
        pool.close()
    assert e.quit_called


def test_an_engine_returned_while_close_drains_the_queue_is_quit(pool, monkeypatch):
    """External review 27.12 (task 39.213): the return read "not closed", close() drained the queue, and only then the
    engine went into it - a Stockfish process left behind until SIGKILL. The check and the put share close()'s lock."""
    real_alive = pool._is_alive

    def alive_while_the_pool_closes(engine):
        pool.close()                      # close() lands between the return's check and its put
        return real_alive(engine)

    with pool.acquire() as e:
        monkeypatch.setattr(pool, "_is_alive", alive_while_the_pool_closes)
    assert e.quit_called and pool._idle.empty()


def test_a_call_that_waited_through_close_spawns_no_engine_and_frees_its_slot(pool):
    """
    Task 51.10: _closed was checked only before the wait for a slot. A call that waited while the pool closed (a
    shutdown) then spawned a Stockfish that close() never quits. The slot it got is given back and nothing is spawned.
    """
    real = pool._slots

    class SlotsClosingDuringTheWait:
        def acquire(self, timeout=None):
            got = real.acquire(timeout=timeout)
            pool.close()             # the shutdown arrives while this call waits
            return got

        def release(self):
            real.release()

    pool._slots = SlotsClosingDuringTheWait()
    with pytest.raises(EngineUnavailableError, match="closed"), pool.acquire():
        pass
    assert pool.spawned == []
    assert real.acquire(blocking=False)  # the slot went back


def test_lease_holds_one_engine_across_uses(monkeypatch, pool):
    monkeypatch.setattr(engine_pool, "get_engine_pool", lambda path: pool)
    with EngineLease("x") as lease:
        with lease.use({"Skill Level": 5}) as a:
            pass
        with lease.use({"Skill Level": 7}) as b:
            pass
        assert a is b
    assert len(pool.spawned) == 1
    assert pool.spawned[0].configured[-1]["Skill Level"] == 7  # the second use() reconfigured the engine
    # after the lease is closed the engine is free
    with pool.acquire():
        pass


def test_lease_releases_broken_engine_and_takes_new_one(monkeypatch, pool):
    monkeypatch.setattr(engine_pool, "get_engine_pool", lambda path: pool)
    lease = EngineLease("x")
    with pytest.raises(TimeoutError), lease.use():
        raise TimeoutError
    assert pool.spawned[0].close_called
    with lease.use() as fresh:
        pass
    lease.close()
    assert fresh is not pool.spawned[0]


def test_get_engine_pool_registry(monkeypatch):
    with pytest.raises(EngineUnavailableError):
        get_engine_pool(None)
    close_all_engine_pools()
    p1 = get_engine_pool("some/path/sf")
    assert get_engine_pool("some/path/sf") is p1
    p1.close()
    assert get_engine_pool("some/path/sf") is not p1  # a closed pool is replaced
    close_all_engine_pools()
    assert engine_pool._pools == {}


# --- Review 2 (03.12.2026, C-05): an engine that failed in any way is killed, never reused -----------------------

@pytest.mark.parametrize("failure", [BrokenPipeError("pipe"), OSError("gone"), KeyError("score"), KeyboardInterrupt()])
def test_any_failure_kills_the_engine_and_frees_the_slot(pool, failure):
    with pytest.raises(type(failure)), pool.acquire() as engine:
        raise failure
    assert engine.close_called and not engine.quit_called  # killed at once, not a polite quit
    assert pool._idle.empty()
    with pool.acquire() as fresh:  # the only slot is free again, and a new process is started
        assert fresh is not engine


def _deaths(kind: str) -> float:
    return engine_pool.ENGINE_DEATHS.labels(kind)._value.get()


def test_an_engine_that_dies_in_use_is_counted_by_kind_but_a_cancelled_caller_is_not(pool):
    """Tasks 39.97 and 39.98: a dying engine answers 503 engine_busy, so only this counter tells it from a busy pool."""
    import chess.engine

    before = _deaths("coach")
    with pytest.raises(chess.engine.EngineTerminatedError), engine_pool.engine_work("coach"), pool.acquire():
        raise chess.engine.EngineTerminatedError("engine process died unexpectedly (exit code: -9)")
    with pytest.raises(engine_pool.EngineFailedError), engine_pool.engine_work("coach"), pool.acquire():
        raise engine_pool.EngineFailedError("Engine failed during a position check")
    with pytest.raises(KeyboardInterrupt), engine_pool.engine_work("coach"), pool.acquire():
        raise KeyboardInterrupt()
    assert _deaths("coach") == before + 2


def test_a_healthy_engine_goes_back_to_the_pool(pool):
    with pool.acquire() as engine:
        pass
    with pool.acquire() as again:
        assert again is engine


# --- Task 41.13: bounded memory, a clean hash per hand-out, the fuse --------------------------------------------------

def test_a_new_process_gets_bounded_hash_and_threads_and_every_hand_out_a_clean_hash(monkeypatch, tmp_path):
    from src.core.config import settings

    exe = tmp_path / "sf"
    exe.write_text("x")
    engines: list[FakeEngine] = []

    def popen(path):
        engine = FakeEngine()
        engine.options.update({"Hash": FakeOption("spin", 1, 33554432), "Threads": FakeOption("spin", 1, 1024),
                               "Clear Hash": FakeOption("button")})
        engines.append(engine)
        return engine

    monkeypatch.setattr("chess.engine.SimpleEngine.popen_uci", popen)
    p = EnginePool(str(exe), 1, 0.1)
    for _ in range(2):
        with p.acquire():
            pass
    engine = engines[0]
    assert len(engines) == 1  # one process, handed out twice
    first = engine.configured[0]
    assert (first["Hash"], first["Threads"]) == (settings.ENGINE_HASH_MB, settings.ENGINE_THREADS)
    assert sum(1 for c in engine.configured if c == {"Clear Hash": None}) == 2
    assert sum(1 for c in engine.configured if "Hash" in c) == 1  # the size is set once, never per hand-out


async def test_the_review_runs_lighter_inside_the_fuse(monkeypatch):
    from src.services import analysis_service
    from src.services.engine_pool import light_analysis

    depths: list[int] = []
    monkeypatch.setattr(analysis_service, "_evaluate_board_sequence_sync", lambda pgn, depth: depths.append(depth) or {})
    await analysis_service.evaluate_pgn("1. e4 e5")
    with light_analysis(True):
        await analysis_service.evaluate_pgn("1. e4 e5")
    assert depths == [analysis_service.REVIEW_DEPTH, analysis_service.LIGHT_REVIEW_DEPTH]


@pytest.mark.parametrize(("waiting", "fuse", "long"), [(10, 50, False), (51, 50, True), (500, 0, False)])
def test_the_fuse_reads_the_analysis_queue(monkeypatch, waiting, fuse, long):
    from src.core.config import settings
    from src.worker import tasks

    closed: list[bool] = []

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            closed.append(True)

        def llen(self, name):
            return waiting

    monkeypatch.setattr(tasks, "create_sync_redis_client", Client)
    monkeypatch.setattr(settings, "ENGINE_FUSE_QUEUE", fuse)
    assert tasks.analysis_queue_is_long() is long
    assert closed == ([] if fuse <= 0 else [True])   # the client is closed after the call (task 39.98)


def test_an_unreachable_broker_never_trips_the_fuse(monkeypatch):
    import redis

    from src.worker import tasks

    class Down:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def llen(self, name):
            raise redis.ConnectionError("down")

    monkeypatch.setattr(tasks, "create_sync_redis_client", Down)
    assert tasks.analysis_queue_is_long() is False


def test_an_idle_engine_that_died_is_not_handed_out(pool):
    """
    Task 42.19 (external review of 07.12): an engine that died while idle in the pool was handed out anyway - the next
    request failed on it before the pool replaced it. A dead idle engine is closed and the next one (or a new process)
    is handed out instead.
    """
    with pool.acquire() as first:
        pass
    first.protocol.returncode = FakeReturncode(True)       # the process died between requests
    with pool.acquire() as second:
        assert second is not first
    assert first.close_called or first.quit_called
    assert len(pool.spawned) == 2


def test_the_fuse_client_has_the_shared_redis_settings():
    """Task 39.98: the fuse built its own client (fixed 1 s timeouts, no retry policy) instead of the shared settings."""
    from src.core.config import settings
    from src.db.redis import create_redis_client, create_sync_redis_client

    with create_sync_redis_client() as client:
        options = client.connection_pool.connection_kwargs
    shared = create_redis_client().connection_pool.connection_kwargs
    for key in ("host", "port", "socket_connect_timeout", "socket_timeout"):
        assert options[key] == shared[key]
    assert options["socket_timeout"] == settings.REDIS_SOCKET_TIMEOUT_S
