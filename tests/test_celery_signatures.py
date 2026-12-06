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
    return [task for name, task in celery_app.tasks.items() if task.__module__.startswith("src.")]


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
