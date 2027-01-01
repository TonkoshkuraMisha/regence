"""
On failure the Redis client answers quickly: fail-open settings (rate_limit etc.) assume short
timeouts, while the default redis-py retries (10 s with growing backoff) stretched every call to ~15 s.
"""

import socket
import time

import pytest
import redis.asyncio as redis

from src.core.config import settings
from src.db import redis as redis_module


def test_client_retries_are_bounded_and_immediate():
    retry = redis_module.create_redis_client().get_retry()
    assert retry._retries == settings.REDIS_RETRIES <= 1
    assert retry._backoff.compute(1) == 0


def test_both_clients_take_the_connection_cap_from_the_setting():
    # redis-py 8 caps a pool at 100 and then refuses the command: the load test of 01.01.2027 lost a move to it.
    assert settings.REDIS_MAX_CONNECTIONS > 100
    assert redis_module.create_redis_client().connection_pool.max_connections == settings.REDIS_MAX_CONNECTIONS
    with redis_module.create_sync_redis_client() as client:
        assert client.connection_pool.max_connections == settings.REDIS_MAX_CONNECTIONS


def test_the_async_client_waits_a_moment_for_a_pooled_connection_instead_of_failing():
    # Review of #1903: the plain pool refuses a command the moment the cap is reached; the API's pool blocks briefly.
    pool = redis_module.create_redis_client().connection_pool
    assert isinstance(pool, redis.BlockingConnectionPool)
    # Short, of the order of the socket timeouts: a call with a database session open holds it for the wait.
    assert pool.timeout == settings.REDIS_POOL_WAIT_S <= 2 * settings.REDIS_SOCKET_TIMEOUT_S
    assert pool.connection_kwargs["decode_responses"] is True
    assert pool.connection_kwargs["socket_timeout"] == settings.REDIS_SOCKET_TIMEOUT_S


@pytest.mark.serial
async def test_unreachable_redis_fails_within_a_few_timeouts():
    with socket.socket() as probe:  # guaranteed free port
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    client = redis_module.create_redis_client(
        host="127.0.0.1", port=port, socket_connect_timeout=0.3, socket_timeout=0.3,
    )
    started = time.perf_counter()
    with pytest.raises((redis.ConnectionError, redis.TimeoutError)):
        await client.ping()
    assert time.perf_counter() - started < 0.3 * (1 + settings.REDIS_RETRIES) + 1.0
    await client.aclose()


def test_a_worker_task_after_one_that_waited_still_gets_a_redis_error_not_a_loop_error():
    """
    Review of #1917: a Celery worker runs each task in its own event loop (worker.tasks._run). The blocking pool's wait
    condition binds to the first loop that waits, so the next task to wait got RuntimeError ("bound to a different event
    loop") - no Redis fail-open path catches that. _run renews the pool after every task.
    """
    import redis.exceptions as redis_exceptions
    from fakeredis.aioredis import FakeConnection

    from src.worker import tasks

    client = redis_module.create_redis_client(connection_class=FakeConnection, max_connections=1, pool_wait_s=0.05)

    async def wait_for_the_only_connection() -> str:
        held = await client.connection_pool.get_connection()
        try:
            await client.get("busy")
        except redis_exceptions.RedisError as exc:
            return type(exc).__name__
        finally:
            await client.connection_pool.release(held)
        return "no error"

    original = redis_module.redis_client
    redis_module.redis_client = client
    try:
        assert [tasks._run(wait_for_the_only_connection()) for _ in range(2)] == ["ConnectionError"] * 2
    finally:
        redis_module.redis_client = original
