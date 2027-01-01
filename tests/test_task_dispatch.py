# --- FILE: tests/test_task_dispatch.py ---
"""
Enqueueing Celery tasks from async code must not block the event loop: previously
analyze_game_task.delay() went straight into the loop and hung the whole worker when the broker was unavailable.
"""

import asyncio
import threading
import time

import pytest

from src.services import task_dispatch
from src.worker.tasks import analyze_game_task


async def _max_loop_stall(coro) -> tuple[object, float]:
    """Runs coro and measures the longest pause the event loop stalled for."""
    ticks: list[float] = []
    done = asyncio.Event()

    async def ticker():
        while not done.is_set():
            ticks.append(time.monotonic())
            await asyncio.sleep(0.01)

    ticker_task = asyncio.create_task(ticker())
    try:
        result = await coro
    finally:
        done.set()
        await ticker_task
    gaps = [b - a for a, b in zip(ticks, ticks[1:], strict=False)] or [0.0]
    return result, max(gaps)


async def test_publish_runs_in_a_thread(no_celery_publish):
    assert await task_dispatch.schedule_game_analysis(7) is True
    assert no_celery_publish == [7]


@pytest.mark.serial
async def test_slow_broker_does_not_block_event_loop(monkeypatch):
    release = threading.Event()

    def hanging_publish(game_id):
        release.wait(5)  # the broker "hangs" for longer than the publish timeout

    monkeypatch.setattr(task_dispatch, "_publish_analysis", hanging_publish)
    monkeypatch.setattr(task_dispatch.settings, "CELERY_PUBLISH_TIMEOUT_S", 0.3)

    published, stall = await _max_loop_stall(task_dispatch.schedule_game_analysis(8))
    release.set()

    assert published is False
    assert stall < 0.2  # the loop kept working while the thread waited for the broker


async def test_broker_failure_starts_cooldown(monkeypatch):
    calls: list[int] = []

    def failing_publish(game_id):
        calls.append(game_id)
        raise ConnectionError("broker is down")

    monkeypatch.setattr(task_dispatch, "_publish_analysis", failing_publish)

    assert await task_dispatch.schedule_game_analysis(1) is False
    # While the pause lasts, new publications do not try to reach the broker and do not spawn threads.
    assert await task_dispatch.schedule_game_analysis(2) is False
    assert calls == [1]

    task_dispatch.reset_broker_cooldown()
    assert await task_dispatch.schedule_game_analysis(3) is False
    assert calls == [1, 3]


async def test_one_task_that_cannot_be_published_does_not_pause_the_others(monkeypatch):
    """
    Task 39.98: any publish failure paused every kind of task for CELERY_BROKER_COOLDOWN_S - a payload kombu cannot
    encode stopped reviews, simulations and imports for 30 s. Only a broker that is down (BROKER_DOWN_ERRORS) pauses.
    """
    from kombu.exceptions import EncodeError, OperationalError

    task_dispatch.reset_broker_cooldown()
    simulated: list[int] = []
    monkeypatch.setattr(task_dispatch, "_publish_simulation", simulated.append)

    def unencodable(game_id):
        raise EncodeError("Object of type bytes is not JSON serializable")

    monkeypatch.setattr(task_dispatch, "_publish_analysis", unencodable)
    assert await task_dispatch.schedule_game_analysis(1) is False
    assert await task_dispatch.schedule_tournament_simulations([5, 6]) == 2      # not paused
    assert simulated == [5, 6]

    def broker_gone(game_id):
        raise OperationalError("Error 111 connecting to redis:6379. Connection refused.")

    monkeypatch.setattr(task_dispatch, "_publish_analysis", broker_gone)
    assert await task_dispatch.schedule_game_analysis(2) is False
    assert await task_dispatch.schedule_tournament_simulations([7]) == 0         # paused: the broker is down
    assert simulated == [5, 6]
    task_dispatch.reset_broker_cooldown()


@pytest.mark.serial
async def test_background_scheduling_returns_immediately(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(task_dispatch, "_publish_analysis", lambda game_id: release.wait(5))

    started = time.monotonic()
    task = task_dispatch.schedule_game_analysis_in_background(9)
    assert time.monotonic() - started < 0.05
    assert task in task_dispatch._background_tasks  # the reference is held, so GC will not collect the task

    release.set()
    assert await task is True
    assert task not in task_dispatch._background_tasks


def test_task_is_bound_to_project_celery_app():
    """With @shared_task the API process published to amqp://localhost instead of the Redis broker."""
    assert analyze_game_task.app.main == "regence_worker"
    assert analyze_game_task.app.conf.broker_url.startswith("redis://")
    assert analyze_game_task.ignore_result is True


async def test_waiting_for_a_free_thread_is_not_the_brokers_slowness(monkeypatch):
    """
    Task 39.250: the publish timeout also ran while the publish waited for a free thread of the network pool (shared with
    direct SMTP and pushes), and the resulting TimeoutError - an OSError - passed for a broker outage and paused every
    publish. The timeout now starts with the thread.
    """
    real_run_network = task_dispatch.run_network

    async def busy_pool(func, *args):
        await asyncio.sleep(0.3)                       # the pool's queue, longer than the publish timeout
        return await real_run_network(func, *args)

    published: list[int] = []
    monkeypatch.setattr(task_dispatch, "run_network", busy_pool)
    monkeypatch.setattr(task_dispatch, "_publish_analysis", published.append)
    monkeypatch.setattr(task_dispatch.settings, "CELERY_PUBLISH_TIMEOUT_S", 0.1)
    assert await task_dispatch.schedule_game_analysis(11) is True
    assert published == [11]
    assert await task_dispatch.schedule_game_analysis(12) is True    # no pause followed


@pytest.mark.serial
async def test_a_slow_letter_publish_that_goes_through_is_not_sent_a_second_time(monkeypatch):
    """Task 39.250: a publish past its timeout may still go through; the letter waits for it instead of going directly."""
    published: list[str] = []

    def slow_publish(to, subject, body):
        time.sleep(0.3)                                # past the timeout, within the outcome wait
        published.append(to)

    monkeypatch.setattr(task_dispatch, "_publish_mail", slow_publish)
    monkeypatch.setattr(task_dispatch.settings, "CELERY_PUBLISH_TIMEOUT_S", 0.05)
    monkeypatch.setattr(task_dispatch, "MAIL_OUTCOME_WAIT_S", 2.0)
    assert await task_dispatch.schedule_mail("a@example.org", "Subject", "Body") is True
    assert published == ["a@example.org"]


@pytest.mark.serial
async def test_a_letter_publish_that_never_finishes_lets_the_letter_go_directly(monkeypatch):
    """Past the outcome wait the letter goes directly: a possible second copy beats a lost one-time link."""
    release = threading.Event()
    monkeypatch.setattr(task_dispatch, "_publish_mail", lambda to, subject, body: release.wait(5))
    monkeypatch.setattr(task_dispatch.settings, "CELERY_PUBLISH_TIMEOUT_S", 0.05)
    monkeypatch.setattr(task_dispatch, "MAIL_OUTCOME_WAIT_S", 0.1)
    try:
        assert await task_dispatch.schedule_mail("a@example.org", "Subject", "Body") is False
    finally:
        release.set()


async def test_a_letter_publish_that_fails_after_its_timeout_lets_the_letter_go_directly(monkeypatch):
    def slow_then_refused(to, subject, body):
        time.sleep(0.2)
        raise ConnectionError("broker is down")

    monkeypatch.setattr(task_dispatch, "_publish_mail", slow_then_refused)
    monkeypatch.setattr(task_dispatch.settings, "CELERY_PUBLISH_TIMEOUT_S", 0.05)
    monkeypatch.setattr(task_dispatch, "MAIL_OUTCOME_WAIT_S", 2.0)
    assert await task_dispatch.schedule_mail("a@example.org", "Subject", "Body") is False
