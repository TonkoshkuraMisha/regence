"""
The re-review marks of task 58.1, step 4, on a real Redis: two runs of the re-review sweep at once - a slow run still
sending when the next hour's starts, or two beat schedulers for a moment - send each unreviewed game for its review
once, because the mark is SET NX EX before the publish. The mark lives REREVIEW_SPACING (the key bounds of
src/core/redis_key_bounds.py). The in-memory stand-in of the unit tests does not run two clients at once, so only this
test proves it.
"""

import os
import threading

import pytest
import redis

from src.services import engine_match
from src.worker import tasks

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

GAMES = list(range(9001, 9001 + engine_match.REREVIEW_BATCH))


@pytest.fixture
def marks():
    """A client of the throwaway test Redis; this test's marks are removed before and after (no FLUSHDB)."""
    client = redis.Redis.from_url(os.environ["TEST_REDIS_URL"])
    keys = [engine_match.rereview_key(game_id) for game_id in GAMES]
    client.delete(*keys)
    yield client
    client.delete(*keys)
    client.close()


def test_two_runs_at_once_send_each_game_once(marks, monkeypatch):
    sent: list[int] = []
    lock = threading.Lock()
    start = threading.Barrier(2)

    def apply_async(args, kwargs, retry):
        with lock:
            sent.append(args[0])

    monkeypatch.setattr(tasks.analyze_game_task, "apply_async", apply_async)
    results: list[int] = []

    def run() -> None:
        with redis.Redis.from_url(os.environ["TEST_REDIS_URL"]) as client:
            start.wait()
            results.append(tasks.send_rereviews(GAMES, client, len(GAMES)))

    runs = [threading.Thread(target=run) for _ in range(2)]
    for thread in runs:
        thread.start()
    for thread in runs:
        thread.join()

    assert sorted(sent) == GAMES
    assert sum(results) == len(GAMES)
    spacing_s = int(engine_match.REREVIEW_SPACING.total_seconds())
    ttl = marks.ttl(engine_match.rereview_key(GAMES[0]))
    assert 0 < ttl <= spacing_s


def test_a_marked_game_waits_out_the_spacing(marks, monkeypatch):
    sent: list[int] = []
    monkeypatch.setattr(tasks.analyze_game_task, "apply_async", lambda args, kwargs, retry: sent.append(args[0]))

    assert tasks.send_rereviews(GAMES[:1], marks, 1) == 1
    assert tasks.send_rereviews(GAMES[:1], marks, 1) == 0    # the next hour: still marked
    marks.delete(engine_match.rereview_key(GAMES[0]))        # the spacing has passed (the TTL ended)
    assert tasks.send_rereviews(GAMES[:1], marks, 1) == 1
    assert sent == GAMES[:1] * 2
