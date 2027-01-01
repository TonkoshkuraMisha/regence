"""
The Redis client - shared by the API and services (redis_client).

The address is the REDIS_HOST and REDIS_PORT settings. Timeouts are short, retries are few (REDIS_CONNECT_TIMEOUT_S,
REDIS_SOCKET_TIMEOUT_S, REDIS_RETRIES): when Redis is unavailable a call must quickly return an error and not hold
login, moves and WebSocket for fifteen seconds. The pool is bounded by REDIS_MAX_CONNECTIONS (redis-py 8's default of 100
refused moves under a load of 200 games); the asynchronous client's pool is a blocking one: past the cap a command waits
up to REDIS_POOL_WAIT_S for a connection to come back, then fails. What exactly is stored in Redis - docs/ARCHITECTURE.md,
section 3.
"""

import logging
from typing import Any

import redis as sync_redis
import redis.asyncio as redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import WatchError
from redis.retry import Retry as SyncRetry

from src.core.config import settings
from src.core.observability import REDIS_POOL_WAITS

logger = logging.getLogger(__name__)


class WaitingConnectionPool(redis.BlockingConnectionPool):
    """
    The blocking pool, made visible: a command that finds every connection busy is counted (regence_redis_pool_waits_total)
    and one that waits in vain is logged - the plain pool's MaxConnectionsError was the only sign of saturation the load
    test of 01.01.2027 had, and waiting quietly would have hidden it (review of #1917).
    """

    async def get_connection(self, *args: Any, **kwargs: Any) -> Any:
        """A pooled connection; past the cap, waits up to `timeout` seconds and counts the wait."""
        if self.can_get_connection():
            return await super().get_connection(*args, **kwargs)  # type: ignore[no-untyped-call]
        REDIS_POOL_WAITS.inc()
        try:
            return await super().get_connection(*args, **kwargs)  # type: ignore[no-untyped-call]
        except RedisConnectionError:
            logger.warning("No pooled Redis connection came back within %s s (cap %s)", self.timeout, self.max_connections)
            raise


def create_redis_client(pool_wait_s: float | None = None, **overrides: Any) -> redis.Redis:
    """
    A Redis client with short timeouts and limited retries.

    redis-py 8 by default retries a command 10 times with a growing pause: when Redis is unavailable
    every call hung for ~15 s, and login, moves and WebSocket froze instead of a quick fail-open.
    One immediate retry survives a connection broken after a Redis restart.

    The pool blocks (review of #1903): with all REDIS_MAX_CONNECTIONS in use, redis-py's plain pool refuses the next
    command at once (MaxConnectionsError), so a burst a moment long failed a player's move; a command now waits up to
    pool_wait_s (REDIS_POOL_WAIT_S) for a connection to come back, then raises ConnectionError. The client owns its pool
    (from_pool) and closes it with itself.
    """
    options = _options(Retry(NoBackoff(), settings.REDIS_RETRIES), overrides)
    wait = settings.REDIS_POOL_WAIT_S if pool_wait_s is None else pool_wait_s
    return redis.Redis.from_pool(WaitingConnectionPool(timeout=wait, **options))


async def renew_pool_for_next_loop(client: Any) -> None:
    """
    Drops the client's pooled connections and gives it a fresh pool with the same settings, for the next event loop. A
    Celery worker runs each task in its own loop (worker.tasks._run): the connections belong to the closing loop (task
    39.61), and so does the blocking pool's wait condition, which an asyncio.Condition binds to the first loop that
    waits - a later task that waited got RuntimeError instead of a Redis error (review of #1917).
    """
    pool = client.connection_pool
    await pool.disconnect()
    if not isinstance(pool, redis.BlockingConnectionPool):
        return  # a plain pool (the tests' in-memory stand-in too) holds no loop-bound condition
    client.connection_pool = type(pool)(timeout=pool.timeout, max_connections=pool.max_connections,
                                        connection_class=pool.connection_class, **pool.connection_kwargs)


def create_sync_redis_client(**overrides: Any) -> sync_redis.Redis:
    """
    The same client for code with no event loop (a Celery task before its own loop starts, task 39.98): the same
    address, timeouts and retries. The caller closes it (a with block): it is not shared between processes.
    """
    return sync_redis.Redis(**_options(SyncRetry(NoBackoff(), settings.REDIS_RETRIES), overrides))


def _options(retry: Any, overrides: dict[str, Any]) -> dict[str, Any]:
    """The connection settings both clients share, with the caller's overrides on top."""
    return {
        "host": settings.REDIS_HOST,
        "port": settings.REDIS_PORT,
        "decode_responses": True,
        "socket_connect_timeout": settings.REDIS_CONNECT_TIMEOUT_S,
        "socket_timeout": settings.REDIS_SOCKET_TIMEOUT_S,
        "retry": retry,
        "max_connections": settings.REDIS_MAX_CONNECTIONS,
        **overrides,
    }


# The global asynchronous Redis client.
# The type Any is deliberate: with decode_responses=True all replies are str, but the redis-py type stubs
# do not express this and describe every reply as bytes | str. Without Any mypy would require
# decoding what is already decoded at every place of use.
redis_client: Any = create_redis_client()


async def delete_if_equal(client: Any, key: str, value: str) -> bool:
    """
    Deletes the key only while it still holds this value - compare and delete in one WATCH/MULTI, so a lock or a link
    taken over by someone else after ours expired is never removed by our late cleanup (a GET then a DELETE could
    remove it between the two). Returns whether it deleted. Used for locks and reservations released by their owner.
    """
    async with client.pipeline(transaction=True) as pipe:
        while True:
            try:
                await pipe.watch(key)
                if await pipe.get(key) != value:
                    await pipe.unwatch()
                    return False
                pipe.multi()
                pipe.delete(key)
                await pipe.execute()
                return True
            except WatchError:
                continue


async def hset_if_absent(client: Any, key: str, mapping: dict[str, str]) -> bool:
    """
    Writes the whole hash only while the key does not exist - the check and every field in one WATCH/MULTI, so nobody
    ever reads the row half written (an HSETNX on one field then an HSET left a moment with that field alone, task 52.2)
    and a row someone else wrote meanwhile is never overwritten. Returns whether it wrote. Used to put a lobby challenge
    back (matchmaker._restore_challenge).
    """
    async with client.pipeline(transaction=True) as pipe:
        while True:
            try:
                await pipe.watch(key)
                if await pipe.exists(key):
                    await pipe.unwatch()
                    return False
                pipe.multi()
                pipe.hset(key, mapping=mapping)
                await pipe.execute()
                return True
            except WatchError:
                continue


async def delete_hash_if_field_equal(client: Any, key: str, field: str, value: str) -> bool:
    """
    Deletes the hash only while it exists and its field still holds this value (a missing field reads as "") - compare
    and delete in one WATCH/MULTI, so a row rewritten by someone else after we read it is never deleted in its place.
    Returns whether it deleted. Used to take a lobby challenge (matchmaker.accept_challenge, task 39.221): only the
    challenge the acceptor read is taken, never one the player published since then. The retry after a conflict ends
    because every writer of a challenge row deletes it or writes a new published_at: the next read decides.
    """
    async with client.pipeline(transaction=True) as pipe:
        while True:
            try:
                await pipe.watch(key)
                if not await pipe.exists(key) or (await pipe.hget(key, field) or "") != value:
                    await pipe.unwatch()
                    return False
                pipe.multi()
                pipe.delete(key)
                await pipe.execute()
                return True
            except WatchError:
                continue


async def keep_latest_owned(client: Any, index_key: str, item_key: str, keep: int, ttl_s: int,
                            companions: tuple[str, ...] = ()) -> None:
    """
    Records item_key as its owner's newest in the list index_key and deletes the owner's items beyond the newest `keep`
    (with the keys item + each suffix of companions) - the bound on how many keys one player's creations hold (task
    39.202: a room per request with no cap let one account fill Redis). The push, the read of the surplus, the trim
    and the index's TTL are one MULTI; the surplus items are deleted right after it (a crash in between leaves them to
    their own TTL). Called by the services that create a key per request (study_room, mini_game_rooms).
    """
    async with client.pipeline(transaction=True) as pipe:
        pipe.lpush(index_key, item_key)
        pipe.lrange(index_key, keep, -1)
        pipe.ltrim(index_key, 0, keep - 1)
        pipe.expire(index_key, ttl_s)
        replies = await pipe.execute()
    dropped = [key.decode() if isinstance(key, bytes) else key for key in replies[1] or []]
    if dropped:
        await client.delete(*(key + suffix for key in dropped for suffix in ("", *companions)))


async def pexpire_if_equal(client: Any, key: str, value: str, ttl_ms: int) -> bool:
    """
    Renews the key's lifetime only while it still holds this value - compare and PEXPIRE in one WATCH/MULTI, so an owner
    whose key expired and was taken by someone else never extends the new holder's key (a GET then a PEXPIRE could, task
    51.6). Returns whether it renewed - whether the caller still holds the key.
    """
    async with client.pipeline(transaction=True) as pipe:
        while True:
            try:
                await pipe.watch(key)
                if await pipe.get(key) != value:
                    await pipe.unwatch()
                    return False
                pipe.multi()
                pipe.pexpire(key, ttl_ms)
                await pipe.execute()
                return True
            except WatchError:
                continue
