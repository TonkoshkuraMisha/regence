"""
Celery reads the signatures of its tasks and signal handlers (binding arguments, accepting **kwargs). An annotation that
only the type checker understands - celery's Task[...] is generic in the stubs, not at run time - breaks that read with a
TypeError, so every task and handler of src.worker must have a signature inspect can evaluate (task 35.16).
"""

import inspect

import pytest
from celery import signals

import src.worker.celery_app as celery_module
import src.worker.tasks  # noqa: F401 - registers the tasks with the app
from src.worker.celery_app import celery_app

# The signals src.worker.celery_app connects to.
SIGNALS = (signals.setup_logging, signals.task_prerun, signals.task_postrun, signals.task_failure, signals.worker_init,
           signals.worker_process_shutdown)


def _our_tasks():
    # Sorted by name: the app registers some tasks in an order that changes with Python's string hashing, and every
    # parallel worker (pytest-xdist, CI) must collect the same tests in the same order or the run stops before it starts.
    tasks = [task for task in celery_app.tasks.values() if task.__module__.startswith("src.")]
    return sorted(tasks, key=lambda task: task.name)


def test_there_are_tasks_to_check():
    assert len(_our_tasks()) >= 4


@pytest.mark.parametrize("task", _our_tasks(), ids=lambda task: task.name)
def test_task_signature_evaluates(task):
    inspect.signature(task.run, annotation_format=inspect.Format.VALUE)


def test_signal_handlers_signatures_evaluate():
    handlers = [receiver() if callable(receiver) and not inspect.isfunction(receiver) else receiver
                for signal in SIGNALS for _key, receiver in signal.receivers]
    ours = [h for h in handlers if getattr(h, "__module__", "") == celery_module.__name__]
    assert len(ours) == len(SIGNALS)
    for handler in ours:
        inspect.signature(handler, annotation_format=inspect.Format.VALUE)


def test_every_task_runs_through_run():
    """
    Task 39.61 (cold audit 10.12): a task that calls asyncio.run itself leaves the shared Redis client's connections bound
    to its closed loop, and the next task of the worker process fails with "Event loop is closed". Only tasks._run may
    open a loop - it drops those connections first.
    """
    import ast
    from pathlib import Path

    tree = ast.parse(Path(src.worker.tasks.__file__).read_text(encoding="utf-8"))
    direct = [node.lineno for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run"
              and isinstance(node.func.value, ast.Name) and node.func.value.id == "asyncio"]
    run_def = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_run")
    assert all(run_def.lineno <= line <= (run_def.end_lineno or 0) for line in direct), direct
