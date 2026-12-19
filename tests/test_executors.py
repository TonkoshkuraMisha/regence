"""
Bounded pools and time limits for background work (task 43.9, cold review 08.12, R-09, R-10): the light work a player
waits for (a password hash, a publish, a letter, a push) runs on its own pool, so a default pool full of engine waits
does not stall it; every Celery task has a time limit, the long ones larger limits, never above the workers' statement
limit's reach.
"""

import ast
import asyncio
import threading
from pathlib import Path

import src.worker.tasks  # noqa: F401 - registers every task on the app
from src.core import executors
from src.worker.celery_app import LONG_TASK_LIMITS, celery_app

SRC = Path(__file__).resolve().parent.parent / "src"
LIGHT_MODULES = ("core/security.py", "services/task_dispatch.py", "services/mailer.py", "services/web_push.py")


def test_the_light_work_never_uses_the_default_pool():
    for relative in LIGHT_MODULES:
        tree = ast.parse((SRC / relative).read_text(encoding="utf-8"))
        bare = [node.lineno for node in ast.walk(tree)
                if (isinstance(node, ast.Attribute) and node.attr == "to_thread")
                or (isinstance(node, ast.Name) and node.id == "to_thread")
                or (isinstance(node, ast.ImportFrom) and any(alias.name == "to_thread" for alias in node.names))]
        assert not bare, f"{relative} runs light work on the default pool (asyncio.to_thread) at lines {bare}"


def test_a_full_default_pool_does_not_stall_the_light_pool():
    release = threading.Event()

    async def scenario() -> str:
        loop = asyncio.get_running_loop()
        from concurrent.futures import ThreadPoolExecutor
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        blocked = asyncio.to_thread(release.wait, 5)                 # the default pool's only thread: an engine wait
        task = asyncio.ensure_future(blocked)
        await asyncio.sleep(0.05)
        answer = await asyncio.wait_for(executors.run_hashing(lambda: "hashed"), 1)
        release.set()
        await task
        return answer

    assert asyncio.run(scenario()) == "hashed"


def test_every_task_has_a_time_limit_and_the_long_ones_their_own():
    conf = celery_app.conf
    assert 0 < conf.task_soft_time_limit < conf.task_time_limit
    for name in celery_app.tasks:
        if name.startswith("celery."):
            continue
        limits = conf.task_annotations.get(name, {})
        soft = limits.get("soft_time_limit", conf.task_soft_time_limit)
        hard = limits.get("time_limit", conf.task_time_limit)
        assert 0 < soft < hard, name
    assert set(LONG_TASK_LIMITS) <= set(celery_app.tasks)


def test_a_network_pool_full_of_slow_calls_does_not_stall_a_sign_in():
    """The review of #810: slow push endpoints fill the network pool; a password hash still gets its thread at once."""
    release = threading.Event()

    async def scenario() -> str:
        slow = [asyncio.ensure_future(executors.run_network(release.wait, 5)) for _ in range(executors.NETWORK_THREADS)]
        await asyncio.sleep(0.05)
        answer = await asyncio.wait_for(executors.run_hashing(lambda: "hashed"), 1)
        release.set()
        await asyncio.gather(*slow)
        return answer

    assert asyncio.run(scenario()) == "hashed"


def test_an_analysis_over_its_time_limit_says_so_and_is_not_retried(monkeypatch):
    from celery.exceptions import SoftTimeLimitExceeded

    from src.worker import tasks

    def over_the_limit(coroutine):
        coroutine.close()
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(tasks, "_run", over_the_limit)
    assert tasks.analyze_game_task.apply(args=(7,)).get() == {"game_id": 7, "status": "timed_out"}


def test_an_analysis_whose_engine_died_is_retried_like_a_busy_one(monkeypatch):
    """Task 39.97: an engine dying mid-review is retried with a fresh one, not logged as failed and left unreviewed."""
    from celery.exceptions import Retry

    from src.services.engine_pool import EngineFailedError
    from src.worker import tasks

    def engine_died(coroutine):
        coroutine.close()
        raise EngineFailedError("Engine failed during the review")

    retried: list[tuple[type[BaseException], int]] = []

    def retry(exc, countdown):
        retried.append((type(exc), countdown))
        raise Retry(exc=exc, when=countdown)       # what Task.retry raises once the retry is scheduled

    monkeypatch.setattr(tasks, "_run", engine_died)
    monkeypatch.setattr(tasks.analyze_game_task, "retry", retry)
    assert tasks.analyze_game_task.apply(args=(7,)).state == "RETRY"
    assert retried == [(EngineFailedError, tasks.ENGINE_BUSY_RETRY_S)]
