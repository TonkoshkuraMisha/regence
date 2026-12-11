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

from src.core import executors
from src.worker.celery_app import LONG_TASK_LIMITS, celery_app

SRC = Path(__file__).resolve().parent.parent / "src"
LIGHT_MODULES = ("core/security.py", "services/task_dispatch.py", "services/mailer.py", "services/web_push.py")


def test_the_light_work_never_uses_the_default_pool():
    for relative in LIGHT_MODULES:
        tree = ast.parse((SRC / relative).read_text(encoding="utf-8"))
        bare = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr == "to_thread"]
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
        answer = await asyncio.wait_for(executors.run_light(lambda: "hashed"), 1)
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
