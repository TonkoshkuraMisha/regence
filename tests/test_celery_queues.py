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


# --- Task 43.9: acks_late where a repeat is harmless -------------------------------------------------------------------

def test_the_tasks_a_repeat_cannot_harm_are_acknowledged_after_the_run():
    from src.worker import celery_app as app_module

    for name in app_module.ACKS_LATE_TASKS:
        assert celery_app.tasks[name].acks_late is True, name
    # A heartbeat redelivered late would hide a stopped scheduler; a push would arrive twice.
    assert celery_app.tasks["beat_heartbeat"].acks_late is False
    assert celery_app.tasks["send_web_push"].acks_late is False
    assert not celery_app.conf.task_reject_on_worker_lost       # a task that kills its worker must not loop


def test_no_acks_late_task_can_outlive_the_brokers_visibility_timeout():
    """A run longer than the visibility timeout would be handed to a second worker while the first is still on it."""
    from src.worker import celery_app as app_module

    assert celery_app.conf.broker_transport_options["visibility_timeout"] == app_module.BROKER_VISIBILITY_TIMEOUT_S
    # Celery's Redis docs: the same value in all three settings (task 43.9, P2-30).
    assert celery_app.conf.result_backend_transport_options["visibility_timeout"] == app_module.BROKER_VISIBILITY_TIMEOUT_S
    assert celery_app.conf.visibility_timeout == app_module.BROKER_VISIBILITY_TIMEOUT_S
    for name in (*app_module.ACKS_LATE_TASKS, "send_mail"):
        hard = celery_app.tasks[name].time_limit or celery_app.conf.task_time_limit   # own limit, else the default
        assert hard < app_module.BROKER_VISIBILITY_TIMEOUT_S, name


def test_a_live_simulation_is_never_claimed_twice():
    """Task 43.9: the claim outlived only 15 minutes of a game the task may play for 30 - a second worker took it."""
    from src.services import tournaments
    from src.worker.celery_app import LONG_TASK_LIMITS

    assert tournaments.CLAIM_TIMEOUT.total_seconds() > LONG_TASK_LIMITS["simulate_tournament_game"][1]


def test_a_letter_waiting_for_its_retry_is_never_handed_to_a_second_worker():
    """Task 39.72: a letter's retry pause reached an hour, the broker's visibility timeout too - it went out twice."""
    from src.services import mailer
    from src.worker import celery_app as app_module

    send_mail_limit = celery_app.tasks["send_mail"].time_limit or celery_app.conf.task_time_limit
    assert mailer.MAIL_RETRY_MAX_S + send_mail_limit < app_module.BROKER_VISIBILITY_TIMEOUT_S


def test_every_scheduled_task_has_its_queue_named():
    """Task 39.72: four scheduled tasks had no route and waited behind engine reviews in the default queue."""
    routes = celery_app.conf.task_routes
    unrouted = sorted({entry["task"] for entry in celery_app.conf.beat_schedule.values()} - set(routes))
    assert unrouted == []
    for name in ("expire_correspondence", "remind_correspondence", "legends_week_start"):
        assert routes[name] == {"queue": NOTIFY_QUEUE}, name
