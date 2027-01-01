"""
The Redis client under many commands at once, on a real Redis (load test of 01.01.2027, task 40.7). Every command in
flight holds a pooled connection; redis-py 8 caps a pool at 100 by default and refuses the next command with
MaxConnectionsError - under 200 simultaneous games a player's move failed with internal_error. The client's cap is now
REDIS_MAX_CONNECTIONS, and its pool blocks: past the cap a command waits up to REDIS_POOL_WAIT_S for a connection to
come back instead of failing at once (review of #1903). The in-memory Redis of the unit tests has no connections, so
only a real server shows it.
"""

import asyncio
import os
import time

import pytest
from redis import exceptions as redis_exceptions

from src.core.config import settings
from src.db import redis as redis_module

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (a real Redis is required)"),
]

# Commands held open at once: above redis-py's default cap of 100, within REDIS_MAX_CONNECTIONS.
IN_FLIGHT = 150
# How long each command holds its connection (BLPOP on an empty key waits this long), seconds.
HOLD_S = 0.5


def _client(**overrides):
    """The project's client pointed at the real test Redis, with the production pool settings unless overridden."""
    url = os.environ["TEST_REDIS_URL"]
    host_port, _, db = url.removeprefix("redis://").partition("/")
    host, _, port = host_port.partition(":")
    # socket_timeout above HOLD_S: the BLPOP waits on the server, not on a silent socket.
    return redis_module.create_redis_client(host=host, port=int(port or 6379), db=int(db or 0), socket_timeout=5,
                                            **overrides)


async def test_more_commands_in_flight_than_redis_py_default_cap_all_succeed():
    assert IN_FLIGHT < settings.REDIS_MAX_CONNECTIONS
    client = _client()
    try:
        results = await asyncio.gather(
            *(client.blpop([f"pool_probe:{n}"], timeout=HOLD_S) for n in range(IN_FLIGHT)), return_exceptions=True,
        )
        errors = [r for r in results if isinstance(r, BaseException)]
        assert not errors, f"{len(errors)} of {IN_FLIGHT} commands failed, first: {errors[0]!r}"
        # Proof, not argument: the commands really held more connections at once than redis-py's default cap.
        assert len(client.connection_pool._available_connections) > 100
    finally:
        await client.aclose()


# A pool far smaller than the burst: SMALL_POOL connections for BURST commands of HOLD_S each.
SMALL_POOL = 5
BURST = 20


async def test_a_burst_past_the_cap_waits_for_connections_instead_of_failing():
    """
    The plain pool refused every command past its cap at once (MaxConnectionsError): 15 of these 20 would fail. The
    blocking pool lets them wait for a connection: BURST / SMALL_POOL waves of HOLD_S each, well inside the wait.
    """
    client = _client(max_connections=SMALL_POOL, pool_wait_s=BURST / SMALL_POOL * HOLD_S * 4)
    try:
        results = await asyncio.gather(
            *(client.blpop([f"pool_wait:{n}"], timeout=HOLD_S) for n in range(BURST)), return_exceptions=True,
        )
        errors = [r for r in results if isinstance(r, BaseException)]
        assert not errors, f"{len(errors)} of {BURST} commands failed, first: {errors[0]!r}"
        assert client.connection_pool.max_connections == SMALL_POOL
    finally:
        await client.aclose()


async def test_a_command_that_waits_past_the_pool_wait_fails_quickly():
    """The wait is bounded: a command that finds no connection within it fails instead of hanging the caller."""
    wait_s = 0.2
    client = _client(max_connections=1, pool_wait_s=wait_s)
    try:
        holder = asyncio.create_task(client.blpop(["pool_wait:holder"], timeout=2))
        await asyncio.sleep(0.1)  # the one connection is taken by the BLPOP
        started = time.perf_counter()
        with pytest.raises(redis_exceptions.ConnectionError) as refused:
            await client.get("pool_wait:other")
        elapsed = time.perf_counter() - started
        # It waited (the plain pool's MaxConnectionsError, a ConnectionError too, comes at once) and no longer than that.
        assert not isinstance(refused.value, redis_exceptions.MaxConnectionsError)
        assert wait_s * 0.8 <= elapsed < wait_s * (1 + settings.REDIS_RETRIES) + 0.5
        await holder
    finally:
        await client.aclose()
