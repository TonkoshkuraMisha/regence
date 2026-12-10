"""
Celery tasks one after another in one worker process, on a real Redis (task 39.61, cold audit 10.12). Each task runs in
its own event loop (src/worker/tasks._run), and the shared Redis client is one object for the process: before the fix
its pooled connections stayed bound to the first task's closed loop and the second task failed with "Event loop is
closed" - a Swiss round committed by arena_rounds never went live. The in-memory Redis of the unit tests has no
connections, so only a real server shows it.
"""

import os

import pytest

from src.db import redis as redis_module
from src.worker import tasks

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (a real Redis is required)"),
]


@pytest.fixture
def worker_redis(monkeypatch):
    """The shared client pointed at the real test Redis, created outside any event loop - as in a worker process."""
    url = os.environ["TEST_REDIS_URL"]
    host_port, _, db = url.removeprefix("redis://").partition("/")
    host, _, port = host_port.partition(":")
    client = redis_module.create_redis_client(host=host, port=int(port or 6379), db=int(db or 0))
    monkeypatch.setattr(redis_module, "redis_client", client)
    return client


def test_tasks_in_a_row_reach_redis(worker_redis):
    async def touch(n: int) -> str:
        await redis_module.redis_client.set("worker_loop_probe", str(n))
        return await redis_module.redis_client.get("worker_loop_probe")

    # Three tasks in a row, each in its own loop, like a worker process running beat tasks minute after minute.
    assert [tasks._run(touch(n)) for n in range(3)] == ["0", "1", "2"]
