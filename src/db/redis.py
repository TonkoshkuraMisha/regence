"""
The Redis client - shared by the API and services (redis_client).

The address is the REDIS_HOST and REDIS_PORT settings. Timeouts are short, retries are few (REDIS_CONNECT_TIMEOUT_S,
REDIS_SOCKET_TIMEOUT_S, REDIS_RETRIES): when Redis is unavailable a call must quickly return an error and not hold
login, moves and WebSocket for fifteen seconds. What exactly is stored in Redis - docs/ARCHITECTURE.md, section 3.
"""

from typing import Any

import redis as sync_redis
import redis.asyncio as redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import WatchError
from redis.retry import Retry as SyncRetry

from src.core.config import settings


def create_redis_client(**overrides: Any) -> redis.Redis:
    """
    A Redis client with short timeouts and limited retries.

    redis-py 8 by default retries a command 10 times with a growing pause: when Redis is unavailable
    every call hung for ~15 s, and login, moves and WebSocket froze instead of a quick fail-open.
    One immediate retry survives a connection broken after a Redis restart.
    """
    return redis.Redis(**_options(Retry(NoBackoff(), settings.REDIS_RETRIES), overrides))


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
