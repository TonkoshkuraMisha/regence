# --- FILE: tests/test_durable_moves.py ---
"""
Task 35.1: an acknowledged move is never lost. The move is durable in Redis; when copying it to the games table fails
right after the move, the game is queued (games:db_sync_pending) and the timeout loop leader catches the copy up, so a
later loss of the Redis state still restores the position with the move. Also: an older copy never overwrites a newer
one, a finished game is left alone, the queue entry survives a newer move, and the startup check reports Redis
persistence that does not fsync every write.
"""

import asyncio

import fakeredis.aioredis
import pytest

from src.api import websockets as ws_module
from src.db.session import make_session_factory
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import game_state as game_state_module
from src.services.game_state import DB_SYNC_PENDING_KEY, REQUIRED_REDIS_PERSISTENCE, state_manager
from tests.test_ws_rate_limit import QueueSocket, _NoDbSession

_CLOSE = object()


@pytest.fixture
def real_redis(monkeypatch):
    """fakeredis: real WATCH/MULTI and sorted-set semantics for the game state."""
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(state_manager, "redis", client)
    monkeypatch.setattr(state_manager, "_missing_state_seen", set())
    return client


@pytest.fixture
def session_factory(db_session, monkeypatch):
    factory = make_session_factory(db_session.bind)
    monkeypatch.setattr(game_state_module, "AsyncSessionLocal", factory)
    return factory


async def _make_game(db_session) -> tuple[Game, User, User]:
    white = User(username="w_durable", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                 rapid_rating=1500, classical_rating=1500)
    black = User(username="b_durable", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                 rapid_rating=1500, classical_rating=1500)
    db_session.add_all([white, black])
    await db_session.commit()
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=True)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(game.id, white.id, black.id, 180000, 0)
    return game, white, black


async def _db_game(factory, game_id: int) -> Game:
    async with factory() as db:
        return await db.get(Game, game_id)


class _FailingDbSession(_NoDbSession):
    """The database fails on the game row (as on a lost connection while copying the move); other reads find nothing."""

    async def get(self, model, *args, **kwargs):
        if model is Game:
            raise ConnectionError("database unavailable")
        return None

    async def rollback(self):
        return None


async def test_a_failed_copy_after_a_move_over_websocket_is_queued_and_the_move_still_reaches_players(
        real_redis, monkeypatch):
    # The copy is written behind the move in its own session (game_state.queue_db_copy, task 40.7): that one fails.
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", _FailingDbSession)
    await state_manager.initialize_game(game_id=91, white_id=911, black_id=912, base_time_ms=60000, increment_ms=0)
    user = User(id=911, username="u911", bullet_rating=1500, blitz_rating=1500, rapid_rating=1500, classical_rating=1500)
    socket = QueueSocket()
    socket.incoming.put_nowait({"action": "make_move", "game_id": 91, "move": "e2e4"})
    socket.incoming.put_nowait(_CLOSE)

    await asyncio.wait_for(ws_module.matchmaking_endpoint(socket, user, _FailingDbSession), timeout=5)

    assert [e["move"] for e in socket.events("move_made")] == ["e2e4"]
    assert await real_redis.zscore(DB_SYNC_PENDING_KEY, "91") is not None


async def test_the_leader_catches_the_copy_up_and_a_later_redis_loss_keeps_the_move(
        real_redis, session_factory, db_session):
    game, white, _ = await _make_game(db_session)
    res = await state_manager.process_atomic_move(game.id, white.id, "cmd-1", "e2e4")
    assert res["status"] == "success"
    await state_manager.mark_db_sync_pending(game.id)  # the copy right after the move failed

    assert await state_manager.sync_pending_games() == 1

    row = await _db_game(session_factory, game.id)
    assert row.state_version == res["state_version"]
    assert "e4" in row.pgn and row.turn == "b"
    assert await real_redis.zcard(DB_SYNC_PENDING_KEY) == 0

    # Redis loses the game: it is restored from the database, with the move.
    await real_redis.delete(state_manager._get_key(game.id))
    restored = await state_manager.get_game_state(game.id)
    assert restored["state_version"] == res["state_version"]
    assert restored["turn"] == "black"


async def test_an_older_copy_never_overwrites_a_newer_one(real_redis, session_factory, db_session):
    game, _, _ = await _make_game(db_session)
    async with session_factory() as db:
        await state_manager._write_db_copy(db, game.id, {"state_version": 3, "pgn": "1. e4 e5 2. Nf3"})
    async with session_factory() as db:
        await state_manager._write_db_copy(db, game.id, {"state_version": 2, "pgn": "1. e4 e5"})

    row = await _db_game(session_factory, game.id)
    assert (row.state_version, row.pgn) == (3, "1. e4 e5 2. Nf3")


async def test_the_queue_entry_stays_when_a_newer_move_arrives_during_the_copy(real_redis, session_factory, db_session):
    game, white, black = await _make_game(db_session)
    first = await state_manager.process_atomic_move(game.id, white.id, "cmd-1", "e2e4")
    await state_manager.mark_db_sync_pending(game.id)
    await state_manager.process_atomic_move(game.id, black.id, "cmd-2", "e7e5")

    # The copy of the first version must not clear the entry: the second move is not in the database yet.
    assert await state_manager._clear_db_sync_pending(game.id, first["state_version"]) is False
    assert await real_redis.zscore(DB_SYNC_PENDING_KEY, str(game.id)) is not None

    await state_manager.sync_pending_games()
    row = await _db_game(session_factory, game.id)
    assert "e5" in row.pgn
    assert await real_redis.zcard(DB_SYNC_PENDING_KEY) == 0


async def test_a_finished_game_is_left_as_finish_game_wrote_it(real_redis, session_factory, db_session):
    game, white, _ = await _make_game(db_session)
    await state_manager.process_atomic_move(game.id, white.id, "cmd-1", "e2e4")
    game.status, game.result, game.pgn = GameStatus.COMPLETED, "1-0", "final record"
    await db_session.commit()
    await state_manager.mark_db_sync_pending(game.id)

    await state_manager.sync_pending_games()

    assert (await _db_game(session_factory, game.id)).pgn == "final record"
    assert await real_redis.zcard(DB_SYNC_PENDING_KEY) == 0


async def test_a_copy_that_keeps_failing_stays_queued(real_redis, monkeypatch, db_session, session_factory):
    game, white, _ = await _make_game(db_session)
    await state_manager.process_atomic_move(game.id, white.id, "cmd-1", "e2e4")
    await state_manager.mark_db_sync_pending(game.id)

    async def broken(*args, **kwargs):
        raise ConnectionError("database unavailable")

    monkeypatch.setattr(state_manager, "_write_db_copy", broken)
    assert await state_manager.sync_pending_games() == 0
    assert await real_redis.zscore(DB_SYNC_PENDING_KEY, str(game.id)) is not None


@pytest.mark.parametrize(("settings", "expected"), [
    (dict(REQUIRED_REDIS_PERSISTENCE), True),
    ({"appendonly": "yes", "appendfsync": "everysec"}, False),
    ({"appendonly": "no", "appendfsync": "everysec"}, False),
])
async def test_startup_check_of_redis_persistence(real_redis, monkeypatch, settings, expected):
    async def config_get(key):
        return {key: settings[key]}

    monkeypatch.setattr(real_redis, "config_get", config_get)
    assert await state_manager.check_redis_durability() is expected


async def test_startup_check_when_config_is_forbidden(real_redis, monkeypatch):
    async def config_get(key):
        raise PermissionError("CONFIG is disabled on this Redis")

    monkeypatch.setattr(real_redis, "config_get", config_get)
    assert await state_manager.check_redis_durability() is False


@pytest.mark.parametrize(("memory", "expected"), [
    ({"maxmemory": "734003200", "maxmemory-policy": "noeviction"}, True),
    ({"maxmemory": "0", "maxmemory-policy": "noeviction"}, False),            # no cap: the kernel kills it at the limit
    ({"maxmemory": "734003200", "maxmemory-policy": "allkeys-lru"}, False),  # a game state could be evicted
])
async def test_startup_check_of_the_redis_memory_cap(real_redis, monkeypatch, memory, expected):
    """Owner decision of 11.12.2026 (review item 4, option "a"): a cap of its own and nothing evicted."""
    async def config_get(key):
        return {key: memory[key]}

    monkeypatch.setattr(real_redis, "config_get", config_get)
    assert await state_manager.check_redis_memory_cap() is expected
