# --- FILE: tests/conftest.py ---

import asyncio
import contextlib
import os
from collections.abc import Iterator

# Tests never send events to the real Sentry, even if the developer's .env sets SENTRY_DSN: the environment variable
# takes precedence over .env and must be set before src.main is imported (init_sentry runs on import).
os.environ["SENTRY_DSN"] = ""
# Tests sign tokens with their own key of the recommended HS256 length (>= 32 bytes), not with the developer's .env
# key: a shorter one makes PyJWT warn on every encode and decode and floods the test output.
os.environ["SECRET_KEY"] = "test-only-signing-key-0123456789abcdef0123456789"
# Tests check the anti-cheat with its default thresholds, not with the private ones a developer's .env may hold
# (task 41.17): an empty JSON object keeps every default of src/core/anticheat_thresholds.py.
os.environ["AC_THRESHOLDS"] = "{}"
# Tests never send real mail, even if the developer's .env sets SMTP: without SMTP_HOST the mailer writes the letter to
# the log (src/services/mailer.py), which the mail tests read. With it, the suite took the real path - the queue or a
# direct SMTP send - and test_mail_goes_to_the_log_without_smtp failed on any host with a filled .env (task 45.15).
os.environ["SMTP_HOST"] = ""

import pytest  # noqa: E402
from anyio.abc import BlockingPortal
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from src.core.security import create_user_token
from src.db.reread_guard import GuardedSession, dropped_changes, reread_site
from src.db.session import get_db, get_session_factory, make_session_factory
from src.main import app
from src.models.base import Base
from src.models.user import User

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

test_engine = create_async_engine(TEST_DATABASE_URL, echo=False, future=True)
# Production's session options (make_session_factory; guard test_session_settings.py): with autoflush on here and off
# there, a change lost before a query (cold audit 23.12, task 39.140) passed every test.
TestSessionLocal = make_session_factory(test_engine)

# The re-reads of the running test that dropped an unflushed change (task 39.150): production only logs one
# (src/db/reread_guard.py), and a test that never reads the stored value back would pass over the loss. Both forms: a
# populate_existing read (the "refresh" event) and a Session.refresh (GuardedSession, task 39.152).
_dropped_changes: list[str] = []


@event.listens_for(Base, "refresh", propagate=True)
def _record_dropped_changes(target, context, attrs):
    if not isinstance(target, Base):  # a test's own probe model (test_session_settings.py) checks the guard itself
        return
    dropped = dropped_changes(target, attrs)
    if dropped:
        _dropped_changes.append(f"{type(target).__name__} ({', '.join(sorted(dropped))}) at {reread_site()}")


GuardedSession.refresh_listeners.append(_record_dropped_changes)


@pytest.fixture
def dropped_rereads():
    """The re-reads of this test that dropped a change - for the tests of the guard itself (test_session_settings.py)."""
    return _dropped_changes


@pytest.fixture(autouse=True)
def no_dropped_changes(request):
    """
    Fails a test in which a re-read dropped an unflushed change (task 39.150): the message names each re-read. A test
    that asks for dropped_rereads drops one on purpose and checks the list itself.
    """
    _dropped_changes.clear()
    yield
    if "dropped_rereads" not in request.fixturenames:
        assert not _dropped_changes, f"a re-read dropped unflushed changes - flush before it: {_dropped_changes}"


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(autouse=True)
async def setup_database():
    # A fresh connection for every test (task 39.247): the in-memory database lives in one pooled connection, and since
    # SQLAlchemy 2.1 its asyncio adapter holds an asyncio.Lock, bound to the event loop of the first test that waited on
    # it - every test runs on its own loop, so a later one failed with "bound to a different event loop". The schema is
    # rebuilt below anyway.
    await test_engine.dispose()
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


class MockPubSub:
    """Stub for Redis Pub/Sub so the background task does not crash."""

    async def subscribe(self, *args, **kwargs):
        pass

    async def unsubscribe(self, *args, **kwargs):
        pass

    async def listen(self):
        while True:  # noqa: ASYNC110 — stub for an "endless" subscription, nothing to wait for
            await asyncio.sleep(3600)


class MockPipeline:
    """
    A pipeline of the in-memory Redis double. WATCH is remembered, and a transaction after it fails with WatchError as
    many times as the test asked (MockAsyncRedis.conflict_next_watched, task 43.17) - so the retry branches of every
    WATCH/MULTI loop run in unit tests too; the real conflicts are proved in tests/integration.
    """

    def __init__(self, redis):
        self.redis = redis
        self.commands = []
        self.watching = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        pass

    async def watch(self, *names):
        self.watching = True

    async def unwatch(self):
        self.watching = False

    async def get(self, name):
        return await self.redis.get(name)

    async def hget(self, name, key):
        return await self.redis.hget(name, key)

    async def exists(self, *names):
        return await self.redis.exists(*names)

    async def zcard(self, name):
        return await self.redis.zcard(name)

    def srem(self, name, *values):
        self.commands.append(("srem", name, values))

    def set(self, name, value, ex=None):
        self.commands.append(("set", name, value, ex))

    def multi(self):
        self.commands = []

    def hset(self, name, key=None, value=None, mapping=None):
        self.commands.append(("hset", name, key, value, mapping))

    def sadd(self, name, *values):
        self.commands.append(("sadd", name, values))

    def expire(self, name, time, nx=False):
        # nx is not modelled: the mock keeps no expiries (expire only reports whether the key exists)
        self.commands.append(("expire", name, time))

    def pexpire(self, name, time):
        self.commands.append(("expire", name, time))

    def incr(self, name, amount=1):
        self.commands.append(("incr", name, amount))

    def incrby(self, name, amount=1):
        self.commands.append(("incr", name, amount))

    def pfadd(self, name, *values):
        self.commands.append(("pfadd", name, values))

    def zadd(self, name, mapping):
        self.commands.append(("zadd", name, mapping))

    def zrem(self, name, *values):
        self.commands.append(("zrem", name, values))

    def zremrangebyscore(self, name, min_score, max_score):
        self.commands.append(("zremrangebyscore", name, min_score, max_score))

    def delete(self, *names):
        self.commands.append(("delete", names))

    def hdel(self, name, *keys):
        self.commands.append(("hdel", name, keys))

    def rpush(self, name, *values):
        self.commands.append(("rpush", name, values))

    def xadd(self, name, fields, maxlen=None, approximate=True):
        self.commands.append(("xadd", name, fields, maxlen, approximate))

    def lpush(self, name, *values):
        self.commands.append(("lpush", name, values))

    def hincrby(self, name, key, amount=1):
        self.commands.append(("hincrby", name, key, amount))

    def ltrim(self, name, start, end):
        self.commands.append(("ltrim", name, start, end))

    def lrange(self, name, start, end):
        self.commands.append(("lrange", name, start, end))

    async def execute(self):
        if self.watching:
            self.watching = False
            if self.redis.watch_conflicts > 0:
                self.redis.watch_conflicts -= 1
                self.commands = []
                from redis.exceptions import WatchError
                raise WatchError("Watched variable changed (MockAsyncRedis.conflict_next_watched)")
        replies = []          # one per queued command: XADD's entry id, None for the rest (no caller reads them)
        for cmd in self.commands:
            if cmd[0] == "lrange":            # a read inside the transaction (redis.keep_latest_owned, task 39.202)
                replies.append(await self.redis.lrange(cmd[1], cmd[2], cmd[3]))
                continue
            if cmd[0] == "incr":              # a counter read back (rate_limit._step_in_window, task 39.212)
                replies.append(await self.redis.incr(cmd[1], cmd[2]))
                continue
            replies.append(await self.redis.xadd(cmd[1], cmd[2], maxlen=cmd[3], approximate=cmd[4])
                           if cmd[0] == "xadd" else None)
            if cmd[0] == "hset":
                mapping = dict(cmd[4] or {})
                if cmd[2] is not None:
                    mapping[cmd[2]] = cmd[3]
                await self.redis.hset(cmd[1], mapping=mapping)
            elif cmd[0] == "sadd":
                await self.redis.sadd(cmd[1], *cmd[2])
            elif cmd[0] == "pfadd":
                await self.redis.pfadd(cmd[1], *cmd[2])
            elif cmd[0] == "srem":
                await self.redis.srem(cmd[1], *cmd[2])
            elif cmd[0] == "zadd":
                await self.redis.zadd(cmd[1], cmd[2])
            elif cmd[0] == "zrem":
                await self.redis.zrem(cmd[1], *cmd[2])
            elif cmd[0] == "zremrangebyscore":
                await self.redis.zremrangebyscore(cmd[1], cmd[2], cmd[3])
            elif cmd[0] == "set":
                await self.redis.set(cmd[1], cmd[2], ex=cmd[3])
            elif cmd[0] == "rpush":
                await self.redis.rpush(cmd[1], *cmd[2])
            elif cmd[0] == "lpush":
                await self.redis.lpush(cmd[1], *cmd[2])
            elif cmd[0] == "hincrby":
                await self.redis.hincrby(cmd[1], cmd[2], cmd[3])
            elif cmd[0] == "ltrim":
                await self.redis.ltrim(cmd[1], cmd[2], cmd[3])
            elif cmd[0] == "expire":
                await self.redis.expire(cmd[1], cmd[2])
            elif cmd[0] == "delete":
                await self.redis.delete(*cmd[1])
            elif cmd[0] == "hdel":
                await self.redis.hdel(cmd[1], *cmd[2])
        self.commands = []
        return replies

    async def sismember(self, name, value):
        return str(value) in self.redis.sets.get(name, set())

    async def hgetall(self, name):
        return await self.redis.hgetall(name)


class MockBatchPipeline:
    """
    A non-transactional pipeline (redis.pipeline(transaction=False)): every command is queued as is and execute() runs
    them in order on the mock, returning their replies - the batch reads of the status dots (task 44.1).
    """

    def __init__(self, redis):
        self.redis = redis
        self.commands = []

    def __getattr__(self, name):
        def queue(*args, **kwargs):
            self.commands.append((name, args, kwargs))
            return self
        return queue

    async def execute(self):
        commands, self.commands = self.commands, []
        return [await getattr(self.redis, name)(*args, **kwargs) for name, args, kwargs in commands]


async def _clear_finished_game(redis, keys: list[str], args: list[str]) -> int:
    """The Python twin of game_state.CLEAR_FINISHED_GAME_LUA for the mock (the script runs on real Redis in
    tests/integration/test_finish_cleanup_script_redis.py)."""
    game_id = args[0]
    state = await redis.hgetall(keys[0])
    for uid in (state.get("white_id"), state.get("black_id")):
        if uid:
            mark = f"user:{uid}:current_game"
            if await redis.get(mark) == game_id:
                await redis.delete(mark)
    await redis.delete(keys[0], keys[1], keys[2])
    await redis.srem(keys[3], game_id)
    await redis.zrem(keys[4], game_id)
    await redis.zrem(keys[5], game_id)
    return 1


def _lua_twins() -> dict:
    """The application's Lua scripts and their Python twins, by script text (MockScript)."""
    from src.services.game_state import CLEAR_FINISHED_GAME_LUA
    return {CLEAR_FINISHED_GAME_LUA: _clear_finished_game}


class MockScript:
    """
    A Lua script registered on the mock (register_script): runs its Python twin from _lua_twins, so a script the mock has
    no twin for fails loudly. The Lua itself is proved on real Redis in tests/integration.
    """

    def __init__(self, redis, script: str):
        self.redis = redis
        self.run = _lua_twins()[script]

    async def __call__(self, keys=None, args=None, client=None):
        return await self.run(self.redis, list(keys or []), [str(arg) for arg in args or []])


class MockConnectionPool:
    """The pool of the mock: nothing to drop (src/worker/tasks._run disconnects the real one after every task)."""

    async def disconnect(self):
        return None


class MockAsyncRedis:
    """High-performance asynchronous in-memory Redis mock for tests."""

    def __init__(self):
        self.connection_pool = MockConnectionPool()
        # How many of the next transactions after a WATCH fail with WatchError (conflict_next_watched).
        self.watch_conflicts = 0
        self.store = {}
        self.sets = {}
        self.lists = {}
        self.kv = {}
        self.zsets = {}
        # Streams (XADD/XRANGE - the tournament chat): name -> [(id, fields)], ids "ms-seq" growing as in Redis.
        self.streams = {}
        self._stream_last = (0, 0)

    def conflict_next_watched(self, times: int = 1) -> None:
        """The next `times` WATCH/MULTI transactions fail with WatchError, as if another client wrote a watched key."""
        self.watch_conflicts = times

    def pubsub(self):
        return MockPubSub()

    def pipeline(self, transaction=True):
        return MockPipeline(self) if transaction else MockBatchPipeline(self)

    def register_script(self, script):
        return MockScript(self, script)

    async def hmget(self, name, *keys):
        bucket = self.store.get(name, {})
        return [bucket.get(str(key)) for key in keys]

    async def hsetnx(self, name, key, value):
        bucket = self.store.setdefault(name, {})
        if key in bucket:
            return 0
        bucket[key] = str(value)
        return 1

    async def hset(self, name, mapping=None, **kwargs):
        if name not in self.store:
            self.store[name] = {}
        if mapping:
            self.store[name].update({str(k): str(v) for k, v in mapping.items()})
        if kwargs:
            self.store[name].update({str(k): str(v) for k, v in kwargs.items()})
        return len(mapping or {}) + len(kwargs)

    async def hget(self, name, key):
        return (await self.hgetall(name)).get(key)

    async def hgetall(self, name):
        return self.store.get(name, {})

    async def hincrby(self, name, key, amount=1):
        bucket = self.store.setdefault(name, {})
        bucket[str(key)] = str(int(bucket.get(str(key), 0)) + amount)
        return int(bucket[str(key)])

    async def hkeys(self, name):
        return list(self.store.get(name, {}).keys())

    async def hlen(self, name):
        return len(self.store.get(name, {}))

    async def hdel(self, name, *keys):
        bucket = self.store.get(name, {})
        removed = sum(1 for key in keys if bucket.pop(str(key), None) is not None)
        return removed

    async def exists(self, *names):
        """How many of the names hold a value of any kind (EXISTS)."""
        return sum(1 for name in names
                   if any(name in container for container in (self.store, self.sets, self.lists, self.kv, self.zsets)))

    async def delete(self, *names):
        count = 0
        for name in names:
            for container in (self.store, self.sets, self.lists, self.kv, self.zsets, self.streams):
                if name in container:
                    del container[name]
                    count += 1
        return count

    async def sadd(self, name, *values):
        if name not in self.sets:
            self.sets[name] = set()
        added = 0
        for v in values:
            if str(v) not in self.sets[name]:
                self.sets[name].add(str(v))
                added += 1
        return added

    # HyperLogLog (daily active players, task 23.3) — in tests the count is exact, using a set.
    async def pfadd(self, name, *values):
        return 1 if await self.sadd(name, *values) else 0

    async def pfcount(self, name):
        return len(self.sets.get(name, set()))

    async def scard(self, name):
        return len(self.sets.get(name, set()))

    async def srem(self, name, *values):
        if name not in self.sets:
            return 0
        removed = 0
        for v in values:
            if str(v) in self.sets[name]:
                self.sets[name].remove(str(v))
                removed += 1
        return removed

    async def smembers(self, name):
        return set(self.sets.get(name, set()))      # a copy, as real Redis returns: a caller may change the set meanwhile

    async def sismember(self, name, value):
        return str(value) in self.sets.get(name, set())

    async def set(self, name, value, ex=None, px=None, nx=False, get=False):
        if nx and name in self.kv:
            return None
        before = self.kv.get(name)
        self.kv[name] = str(value)
        return before if get else True

    async def pexpire(self, name, time):
        return name in self.kv

    async def expire(self, name, time):
        return any(name in c for c in (self.store, self.sets, self.lists, self.kv, self.zsets, self.streams))

    async def xadd(self, name, fields, maxlen=None, approximate=True):
        import time as _time
        ms = int(_time.time() * 1000)
        last_ms, last_seq = self._stream_last
        self._stream_last = (ms, 0) if ms > last_ms else (last_ms, last_seq + 1)
        entry_id = f"{self._stream_last[0]}-{self._stream_last[1]}"
        entries = self.streams.setdefault(name, [])
        entries.append((entry_id, dict(fields)))
        if maxlen is not None and len(entries) > maxlen:
            del entries[:len(entries) - maxlen]
        return entry_id

    async def xrange(self, name, min="-", max="+", count=None):
        def key(entry_id):
            ms, seq = entry_id.split("-")
            return int(ms), int(seq)
        exclusive = min.startswith("(")
        low = None if min == "-" else key(min.lstrip("("))
        found = [(entry_id, fields) for entry_id, fields in self.streams.get(name, [])
                 if low is None or key(entry_id) > low or (not exclusive and key(entry_id) == low)]
        return found[:count] if count else found

    async def publish(self, channel, message):
        self.published = getattr(self, "published", [])
        self.published.append((channel, message))
        return 0

    async def zcard(self, name):
        return len(self.zsets.get(name, {}))

    async def zremrangebyscore(self, name, min_score, max_score):
        zset = self.zsets.get(name, {})
        doomed = [k for k, v in zset.items() if float(min_score) <= v <= float(max_score)]
        for k in doomed:
            del zset[k]
        return len(doomed)

    async def get(self, name):
        return self.kv.get(name)

    async def ping(self):
        return True

    async def getdel(self, name):
        return self.kv.pop(name, None)

    async def incr(self, name, amount=1):
        value = int(self.kv.get(name, 0)) + amount
        self.kv[name] = str(value)
        return value

    async def decr(self, name, amount=1):
        return await self.incr(name, -amount)

    async def rpush(self, name, *values):
        if name not in self.lists:
            self.lists[name] = []
        for v in values:
            self.lists[name].append(v)
        return len(self.lists[name])

    async def lpush(self, name, *values):
        lst = self.lists.setdefault(name, [])
        for v in values:
            lst.insert(0, v)
        return len(lst)

    async def llen(self, name):
        return len(self.lists.get(name, []))

    async def ltrim(self, name, start, end):
        lst = self.lists.get(name, [])
        self.lists[name] = lst[start:] if end == -1 else lst[start:end + 1]
        return True

    async def lrange(self, name, start, end):
        lst = self.lists.get(name, [])
        if end == -1:
            return lst[start:]
        return lst[start:end + 1]

    async def zadd(self, name, mapping, nx=False, xx=False, gt=False):
        # As Redis: NX only adds, XX only updates, GT updates only to a greater score (and still adds without XX).
        if name not in self.zsets:
            self.zsets[name] = {}
        added = 0
        for k, v in mapping.items():
            k = str(k)
            if nx and k in self.zsets[name]:
                continue
            if xx and k not in self.zsets[name]:
                continue
            if gt and k in self.zsets[name] and float(v) <= self.zsets[name][k]:
                continue
            if k not in self.zsets[name] or self.zsets[name][k] != float(v):
                added += 1
            self.zsets[name][k] = float(v)
        return added

    async def zrange(self, name, start, end):
        if name not in self.zsets:
            return []
        sorted_items = sorted(self.zsets[name].items(), key=lambda x: x[1])
        keys = [k for k, v in sorted_items]
        if end == -1:
            return keys[start:]
        return keys[start:end + 1]

    async def zrevrange(self, name, start, end):
        keys = list(reversed(await self.zrange(name, 0, -1)))
        return keys[start:] if end == -1 else keys[start:end + 1]

    async def mget(self, keys):
        return [self.kv.get(key) for key in keys]

    async def zrangebyscore(self, name, min_score, max_score, start=None, num=None):
        zset = self.zsets.get(name, {})
        keys = [k for _, k in sorted((v, k) for k, v in zset.items() if float(min_score) <= v <= float(max_score))]
        if start is None:
            return keys
        return keys[start:start + num]  # LIMIT offset count, as Redis

    async def zscore(self, name, value):
        return self.zsets.get(name, {}).get(str(value))

    async def zrem(self, name, *values):
        if name not in self.zsets:
            return 0
        removed = 0
        for v in values:
            if v in self.zsets[name]:
                del self.zsets[name][v]
                removed += 1
        return removed


@pytest.fixture(autouse=True)
def scripted_bots(monkeypatch):
    """
    The bots answer a test's scripted line where it has one (tests/bot_script.py, task 43.5); elsewhere their own choice.
    """
    import chess

    from src.services.bots.base import HistoricalBot
    from tests import bot_script

    bot_script.SCRIPT.clear()
    real_choose = HistoricalBot.choose_move

    def choose(self, fen, seen_positions=()):
        board = chess.Board(fen)
        uci = bot_script.SCRIPT.get(board.fen())
        if uci is None:
            return real_choose(self, fen, seen_positions)
        move = chess.Move.from_uci(uci)
        san = board.san(move)
        board.push(move)
        return {"uci": uci, "san": san, "fen_after": board.fen(), "source": "engine",
                "comment": {"key": "engine", "params": {}}}

    monkeypatch.setattr(HistoricalBot, "choose_move", choose)


@pytest.fixture(autouse=True)
def no_board_grace(monkeypatch):
    """The board grace (task 45.13) is tested in tests/test_board_sockets.py; elsewhere a closed board is judged at once."""
    monkeypatch.setattr("src.services.connection_manager.BOARD_GRACE_S", 0)


@pytest.fixture(autouse=True)
def inline_followups(monkeypatch):
    """
    The post-game follow-up runs in the caller in tests (task 43.13): the tests that check its effects (the next round,
    the anti-cheat, the analysis queue) see them at once; tests/test_followup_background.py checks the background path.
    """
    from src.services.game_state import state_manager
    monkeypatch.setattr(state_manager, "followups_inline", True)
    # The copy queue after a move (task 40.7) and the background tasks start empty in every test: a test that failed
    # with a copy waiting must not make a later one skip its copy or wait for ever.
    monkeypatch.setattr(state_manager, "_db_copy_latest", {})
    monkeypatch.setattr(state_manager, "_db_copy_running", set())
    monkeypatch.setattr(state_manager, "_db_copy_task_on", False)
    monkeypatch.setattr(state_manager, "_followups", set())


@pytest.fixture(autouse=True)
def override_redis(monkeypatch):
    mock_redis = MockAsyncRedis()

    monkeypatch.setattr("src.services.game_state.redis_client", mock_redis)
    monkeypatch.setattr("src.services.connection_manager.redis_client", mock_redis)
    monkeypatch.setattr("src.db.redis.redis_client", mock_redis)

    from src.services.connection_manager import manager
    from src.services.game_state import state_manager

    monkeypatch.setattr(state_manager, "redis", mock_redis)
    monkeypatch.setattr(state_manager, "_outage_owed", False)   # what this process saw owed starts clean per test
    from src.services.matchmaker import matchmaker as _matchmaker
    monkeypatch.setattr(_matchmaker, "_entries_without_settings", set())   # the prune's sightings start empty per test
    monkeypatch.setattr(manager, "redis", mock_redis)
    monkeypatch.setattr(manager, "pubsub", mock_redis.pubsub())
    # The tablebase answers are cached in the process (task 39.202): each test starts with an empty cache, as it did
    # with the per-test mock Redis.
    from src.services import tablebase
    tablebase._CACHE.clear()
    # The WebSocket message limits count in the process (rate_limit.consume_in_process, task 40.7): each test starts with
    # empty counters, as it did when they lived in the per-test mock Redis.
    from src.api import rate_limit
    rate_limit._process.clear()


@pytest.fixture(autouse=True)
def service_sessions_use_test_db(monkeypatch):
    """
    Services that open their own session (restoring game state from the DB, the timeout loop,
    the matchmaker without a passed session) take the factory from their own module, not through
    FastAPI dependencies. Without the patch they would hit the database from .env — tests would read the
    developer's real database and depend on its contents.
    """
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", TestSessionLocal)
    monkeypatch.setattr("src.services.matchmaker.AsyncSessionLocal", TestSessionLocal)
    monkeypatch.setattr("src.services.mailer.AsyncSessionLocal", TestSessionLocal)
    monkeypatch.setattr("src.services.house_bots.AsyncSessionLocal", TestSessionLocal)
    monkeypatch.setattr("src.services.email_links.AsyncSessionLocal", TestSessionLocal)


@pytest.fixture(autouse=True)
def no_strength_reference(monkeypatch):
    """
    The strength reference move (task 10.5) is off by default: tests with a patched engine analysis stay
    deterministic even where a real Stockfish is installed. Strength tests enable it themselves.
    """
    from src.services.bots import base as bots_base

    monkeypatch.setattr(bots_base, "strength_reference_move", lambda *args, **kwargs: None)


@pytest.fixture(autouse=True)
def terms_consent_not_required(monkeypatch):
    """Registrations in tests do not pass consent to the terms (task 23.1); test_legal_consent.py tests it."""
    from src.core.config import settings

    monkeypatch.setattr(settings, "REQUIRE_TERMS_CONSENT", False)


_PUBLISHED_SIMULATIONS: list[int] = []


@pytest.fixture
def published_simulations() -> list[int]:
    """IDs of tournament games queued for simulation in this test."""
    return _PUBLISHED_SIMULATIONS


_PUBLISHED_PUSHES: list[tuple[int, dict]] = []
# Addresses of the letters queued for the worker in a test (task 41.1).
_PUBLISHED_MAIL: list[str] = []


@pytest.fixture
def published_pushes() -> list[tuple[int, dict]]:
    """Web Push tasks queued in this test: (user id, notification)."""
    return _PUBLISHED_PUSHES


@pytest.fixture(autouse=True)
def no_celery_publish(monkeypatch):
    """Tests do not publish tasks to the broker: the list of published game ids is for assertions."""
    from src.services import task_dispatch

    published: list[int] = []
    monkeypatch.setattr(task_dispatch, "_publish_analysis", published.append)
    # Tournament games (task 15.2) — a separate list: published_simulations.
    monkeypatch.setattr(task_dispatch, "_publish_simulation", _PUBLISHED_SIMULATIONS.append)
    # Parsing of games from other sites (task 24.1) is also in the background; tests call it directly.
    monkeypatch.setattr(task_dispatch, "_publish_imported_analysis", lambda imported_id: None)
    # Web Push (task 24.2): the queued (user id, notification) pairs - the published_pushes fixture.
    monkeypatch.setattr(task_dispatch, "_publish_web_push",
                        lambda user_id, notification: _PUBLISHED_PUSHES.append((user_id, notification)))
    # Letters (task 41.1) never reach a real broker from a test: a local Redis would otherwise take them.
    monkeypatch.setattr(task_dispatch, "_publish_mail", lambda to, subject, body: _PUBLISHED_MAIL.append(to))
    _PUBLISHED_MAIL.clear()
    _PUBLISHED_PUSHES.clear()
    _PUBLISHED_SIMULATIONS.clear()
    task_dispatch.reset_broker_cooldown()
    yield published
    task_dispatch.reset_broker_cooldown()


@pytest.fixture(autouse=True)
def fresh_guest_arena_tables():
    """The guests' arena table cache (task 43.12) lives in the process; arena ids repeat between tests: start empty."""
    from src.services import arena as arena_service
    arena_service._guest_tables.clear()
    yield
    arena_service._guest_tables.clear()


# The instant every test's limiter windows are counted at: a multiple of a day, so a minute, an hour and a day window all
# start there and a test has the whole window to itself.
RATE_LIMIT_TEST_INSTANT = 1_700_006_400.0


@pytest.fixture(autouse=True)
def _one_rate_limit_window(monkeypatch):
    """
    Every test counts its requests in one fixed limiter window (rate_limit.window_clock), whatever the wall clock does:
    a test expecting the third request refused must not pass two in one minute and the third in the next (merge train
    101). A test that needs time to pass for the limiter patches window_clock itself.
    """
    from src.api import rate_limit as rate_limit_module

    monkeypatch.setattr(rate_limit_module, "window_clock", lambda: RATE_LIMIT_TEST_INSTANT)


@pytest.fixture
def freeze_rate_limit_window(monkeypatch):
    """
    Pins the time for the window calculation in rate_limit.py (a multiple of RATE_LIMIT_WINDOW_S from the start of
    the epoch): several requests in a row within a test must land in the same window regardless of the
    actual execution speed — otherwise the test occasionally fails if the window changes between requests. The window
    itself is now pinned for every test (_one_rate_limit_window); this also pins the process clock, which the in-process
    fallback counters expire by.
    """
    from src.api import rate_limit as rate_limit_module

    monkeypatch.setattr(rate_limit_module.time, "time", lambda: 1_700_000_000.0)


async def override_get_db():
    async with TestSessionLocal() as session:
        yield session


app.dependency_overrides[get_db] = override_get_db
app.dependency_overrides[get_session_factory] = lambda: TestSessionLocal


@pytest.fixture
async def db_session():
    async with TestSessionLocal() as session:
        yield session


@pytest.fixture(autouse=True)
def _health_database_answers(monkeypatch):
    """/health checks PostgreSQL with its own session, outside get_db, so the overrides above do not reach it.

    Without this stub a test that calls /health opens a real asyncpg connection (or waits for the timeout when Docker
    is down) and leaves its cancel coroutine un-awaited. A test of the "database is down" branch patches it again.
    """
    import src.main as main_module

    async def answers() -> None:
        return None

    monkeypatch.setattr(main_module, "_check_database", answers)


# How long a test request waits for the app's background tasks to finish (SettlingTestClient): far above what queueing
# a task to the patched broker takes, so only a hung task reaches it - and the test then fails on what it reads.
BACKGROUND_SETTLE_S = 10.0


async def _settle_background_tasks() -> None:
    """
    Waits for the tasks task_dispatch started without awaiting them on this request's event loop (and those they start).
    A task of another loop is not waited for: the test's own loop stands still while the request runs, so such a task
    could not finish before the timeout, and every request of the test would wait it out.
    """
    from src.services import task_dispatch

    loop = asyncio.get_running_loop()
    while pending := [task for task in task_dispatch._background_tasks if task.get_loop() is loop and not task.done()]:
        done, _ = await asyncio.wait(pending, timeout=BACKGROUND_SETTLE_S)
        if not done:
            return


class SettlingTestClient(TestClient):
    """
    The app's test client whose every request also lets the tasks the app started in the background finish (task 39.159).
    A request of a client without a `with` block runs on an event loop of its own that closes after the answer and
    cancels a task still pending there - the simulation queueing a tournament request starts in the background
    (task_dispatch.schedule_tournament_simulations_in_background) published nothing in one CI run of train 174, and a
    test read that race instead of the app's behaviour. In production the server's loop keeps running and the task ends.
    """

    @contextlib.contextmanager
    def _portal_factory(self) -> Iterator[BlockingPortal]:
        with super()._portal_factory() as portal:
            try:
                yield portal
            finally:
                if self.portal is None:            # the request's own loop: settle before it closes
                    portal.call(_settle_background_tasks)


@pytest.fixture
def client():
    return SettlingTestClient(app)


@pytest.fixture
async def test_user_1(db_session):
    user = User(
        username="player1", hashed_password="fakehash", bullet_rating=1200,
        blitz_rating=1200, rapid_rating=1200, classical_rating=1200
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest.fixture
async def test_user_2(db_session):
    user = User(
        username="player2", hashed_password="fakehash", bullet_rating=1200,
        blitz_rating=1200, rapid_rating=1200, classical_rating=1200
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest.fixture
def token_user_1(test_user_1):
    return create_user_token(test_user_1)


@pytest.fixture
def token_user_2(test_user_2):
    return create_user_token(test_user_2)
