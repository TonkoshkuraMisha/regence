"""
The Redis client under many commands at once, on a real Redis (load test of 01.01.2027, task 40.7). Every command in
flight holds a pooled connection; redis-py 8 caps a pool at 100 by default and refuses the next command with
MaxConnectionsError - under 200 simultaneous games a player's move failed with internal_error. The client's cap is now
REDIS_MAX_CONNECTIONS. The in-memory Redis of the unit tests has no connections, so only a real server shows it.
"""

import asyncio
import os

import pytest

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


def _client():
    """The project's client pointed at the real test Redis, with the production pool settings."""
    url = os.environ["TEST_REDIS_URL"]
    host_port, _, db = url.removeprefix("redis://").partition("/")
    host, _, port = host_port.partition(":")
    # socket_timeout above HOLD_S: the BLPOP waits on the server, not on a silent socket.
    return redis_module.create_redis_client(host=host, port=int(port or 6379), db=int(db or 0), socket_timeout=5)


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
