# --- FILE: tests/test_celery_queues.py ---
"""
Celery queues (task A.4, task 39.22): game analysis, tournament simulation and what a player waits for (letters, Web
Push) do not delay each other, and every queue has a worker in production and in development.
"""

import re
from pathlib import Path

from src.worker.celery_app import ANALYSIS_QUEUE, NOTIFY_QUEUE, QUEUES, SIMULATION_QUEUE, celery_app
from src.worker.tasks import (
    analyze_game_task,
    arena_reminders,
    arena_rounds,
    send_mail_task,
    send_web_push_task,
    simulate_tournament_game_task,
)

ROOT = Path(__file__).resolve().parent.parent


def route(task) -> str:
    return celery_app.amqp.router.route({}, task.name)["queue"].name


def test_analysis_and_simulation_go_to_separate_queues():
    assert route(analyze_game_task) == ANALYSIS_QUEUE
    assert route(simulate_tournament_game_task) == SIMULATION_QUEUE
    assert celery_app.conf.task_default_queue == ANALYSIS_QUEUE


def test_letters_and_pushes_never_wait_behind_engine_work():
    """Task 39.22: a password-reset link sat behind hundreds of reviews in the analysis queue after a big arena."""
    assert route(send_mail_task) == NOTIFY_QUEUE
    assert route(send_web_push_task) == NOTIFY_QUEUE
    assert NOTIFY_QUEUE not in (ANALYSIS_QUEUE, SIMULATION_QUEUE)


def test_minute_sharp_arena_tasks_never_wait_behind_engine_work():
    """Task 39.66 (cold audit 10.12): a round start or a start reminder waited behind Stockfish reviews."""
    assert route(arena_rounds) == NOTIFY_QUEUE
    assert route(arena_reminders) == NOTIFY_QUEUE


def test_every_routed_queue_is_a_known_queue():
    routed = {entry["queue"] for entry in celery_app.conf.task_routes.values()} | {celery_app.conf.task_default_queue}
    assert routed == set(QUEUES)


def test_every_queue_has_a_worker_in_production_and_development():
    compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    listened = set(re.findall(r'"-Q", "([\w,]+)"', compose))
    assert {queue for entry in listened for queue in entry.split(",")} == set(QUEUES)
    for guide in ("start_dev.ps1", "WORKFLOW.md"):  # the script and the manual instructions for a developer
        dev = (ROOT / guide).read_text(encoding="utf-8")
        dev_queues = re.search(r"--pool=solo -Q ([\w,]+)", dev)
        assert dev_queues and set(dev_queues.group(1).split(",")) == set(QUEUES), guide
