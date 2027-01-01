# --- FILE: src/services/task_dispatch.py ---
"""
Queueing Celery background tasks from async code.

apply_async/delay is a synchronous network call to the broker. Made directly in the event loop, with a
slow or unavailable broker it hung the whole worker: moves, clocks and all WebSockets stood still
while kombu tried to connect (about 4 s for every finished game).

Here the publishing:
* goes in a thread of the network pool (src/core/executors.submit_network, task 43.9); the reviews and simulations are
  not awaited by their callers (the game result is broadcast at once), a letter and a Web Push are (one quick
  publish, and the end of a Celery task would drop an unfinished background one);
* is timed from the moment its thread starts (_publish, task 39.250): the wait for a free thread of the pool, shared
  with direct SMTP and pushes, is not the broker's slowness - counted in the timeout, a busy pool passed for a broker
  outage and paused every publish for CELERY_BROKER_COOLDOWN_S;
* has no publish retries and uses a short connection timeout (see celery_app) so that the thread
  does not hang for long;
* after a broker failure (a refused or lost connection, a timeout - BROKER_DOWN_ERRORS) is skipped for
  CELERY_BROKER_COOLDOWN_S: otherwise every finished game would spawn another hung thread. A failure of one task's
  own publish (a payload that cannot be encoded) does not pause the others (task 39.98). The game analysis is
  optional - it can still be computed on request on the game page.

Called by: src/services/game_state.py and src/api/bots.py (game analysis), src/api/bots.py and src/api/tournaments.py
(tournament bot games), src/api/game_import.py (review of imported games), src/services/notifications.py (Web Push,
task 24.2), src/services/mailer.py (letters with retries, task 41.1). The tasks themselves are in src/worker/tasks.py.
Settings: CELERY_PUBLISH_TIMEOUT_S, CELERY_BROKER_COOLDOWN_S (src/core/config.py).
"""

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import redis
from celery.exceptions import SoftTimeLimitExceeded
from kombu.exceptions import OperationalError

from src.core.config import settings
from src.core.executors import submit_network
from src.core.types import JsonObject
from src.worker.tasks import (
    analyze_game_task,
    analyze_imported_game_task,
    send_mail_task,
    send_web_push_task,
    simulate_tournament_game_task,
)

logger = logging.getLogger(__name__)

# Moment (time.monotonic) until which publishing is skipped after a broker failure; shared by all kinds of tasks.
_broker_down_until = 0.0


class PublishStillRunning(Exception):
    """
    A publish whose thread started but did not finish within CELERY_PUBLISH_TIMEOUT_S: the broker is slow. The thread is
    not stopped and may still publish (task 39.250) - `job` is its future, for a caller that must know the outcome.
    """

    def __init__(self, job: asyncio.Future[None]) -> None:
        super().__init__("the publish is still running")
        self.job = job


class NetworkPoolBusy(Exception):
    """
    No thread of the network pool took the publish within CELERY_PUBLISH_QUEUE_WAIT_S (direct letters and pushes ahead of
    it): not published, and not the broker's fault - nothing is paused. The queued publish is withdrawn.
    """


# What a publish raises when the broker itself is unreachable or too slow (task 39.98): kombu wraps a refused or lost
# connection in OperationalError, a publish that outlives its timeout is PublishStillRunning, a socket failure an
# OSError. Only these pause publishing; any other failure (a payload that cannot be encoded, a bug, a busy pool)
# concerns one task, and pausing for it stopped every review, simulation and import for CELERY_BROKER_COOLDOWN_S.
# A replica promoted during a failover answers writes with ReadOnlyError until it is a primary: the broker is down too.
BROKER_DOWN_ERRORS: tuple[type[Exception], ...] = (
    OperationalError, OSError, redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError, PublishStillRunning,
)
# How much longer a letter waits for the real outcome of a publish that outlived CELERY_PUBLISH_TIMEOUT_S, seconds (task
# 39.250): sent directly at once, it arrived twice when the slow publish went through after all. Past this wait the
# outcome is still unknown and the letter goes directly (a possible second copy beats a lost one-time link).
MAIL_OUTCOME_WAIT_S = 10.0
# Strong references to background tasks: without them the event loop may collect a task before it finishes.
_background_tasks: set[asyncio.Task[Any]] = set()


def _log_late_outcome(job: asyncio.Future[None]) -> None:
    """The done-callback of every publish: retrieves its exception, and logs one nobody awaited any more."""
    if job.cancelled() or job.exception() is None:
        return
    logger.warning("A publish failed after its caller stopped waiting (%s)", job.exception().__class__.__name__)


async def _publish(func: Callable[..., None], *args: Any) -> None:
    """
    Runs a synchronous publish in a thread of the network pool and waits for it: up to CELERY_PUBLISH_QUEUE_WAIT_S for a
    free thread (the pool's queue, not the broker: past it NetworkPoolBusy, the publish withdrawn), then up to
    CELERY_PUBLISH_TIMEOUT_S from the moment the thread starts (past it PublishStillRunning). The thread's own failure
    is raised as is.
    """
    loop = asyncio.get_running_loop()
    started: asyncio.Future[None] = loop.create_future()

    def mark_started() -> None:
        if not started.done():
            started.set_result(None)

    def run() -> None:
        try:
            loop.call_soon_threadsafe(mark_started)
        except RuntimeError:  # the loop closed (its asyncio.run ended): nobody waits, the publish still goes out
            logger.debug("A publish started after its event loop closed")
        func(*args)

    queued = submit_network(run)
    job = asyncio.wrap_future(queued)
    job.add_done_callback(_log_late_outcome)
    await asyncio.wait({started, job}, timeout=settings.CELERY_PUBLISH_QUEUE_WAIT_S,
                       return_when=asyncio.FIRST_COMPLETED)
    if not started.done() and queued.cancel():  # False: a thread has just taken it - then it is waited for below
        raise NetworkPoolBusy
    try:
        await asyncio.wait_for(asyncio.shield(job), timeout=settings.CELERY_PUBLISH_TIMEOUT_S)
    except TimeoutError:
        if job.done():
            return job.result()  # finished on the deadline (or raised a socket timeout of its own): its real outcome
        raise PublishStillRunning(job) from None


def _pause_if_broker_down(exc: Exception) -> None:
    """After a failed publish: skip publishing for CELERY_BROKER_COOLDOWN_S if the broker is down (BROKER_DOWN_ERRORS)."""
    global _broker_down_until
    if isinstance(exc, NetworkPoolBusy):
        logger.warning("The network pool is busy: a publish was withdrawn, publishing goes on")
    elif isinstance(exc, BROKER_DOWN_ERRORS):
        _broker_down_until = time.monotonic() + settings.CELERY_BROKER_COOLDOWN_S
        logger.error("The broker is down (%s); skipping publishes for %s s", exc.__class__.__name__,
                     settings.CELERY_BROKER_COOLDOWN_S)
    else:
        logger.error("A task publish failed for a reason other than the broker; publishing goes on", exc_info=exc)


def _publish_analysis(game_id: int) -> None:
    """Synchronous publishing of a game analysis task; called in a thread, without retries."""
    analyze_game_task.apply_async(args=(game_id,), retry=False)


async def schedule_game_analysis(game_id: int) -> bool:
    """Queues a game's background analysis. Returns True if the task was published."""
    if time.monotonic() < _broker_down_until:
        logger.debug("Broker cooldown: skipping analysis task for game %s", game_id)
        return False

    try:
        await _publish(_publish_analysis, game_id)
        return True
    except SoftTimeLimitExceeded:
        raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
    except Exception as exc:  # including PublishStillRunning
        _pause_if_broker_down(exc)
        logger.error(
            "Could not schedule analysis task for game %s (%s)", game_id, exc.__class__.__name__,
        )
        return False


def schedule_game_analysis_in_background(game_id: int) -> asyncio.Task[bool]:
    """Starts queueing a task without waiting for it. The reference to the task is kept until it finishes."""
    task = asyncio.create_task(schedule_game_analysis(game_id))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


def _publish_web_push(user_id: int, notification: JsonObject) -> None:
    """Synchronous publishing of a Web Push task; called in a thread, without retries."""
    send_web_push_task.apply_async(args=(user_id, notification), retry=False)


async def schedule_web_push(user_id: int, notification: JsonObject) -> bool:
    """
    Queues a Web Push of a delivered notification (task 24.2). Awaited by the caller (it is one quick publish), so it also
    works at the end of a Celery task, whose event loop would drop an unfinished background task. True - published.
    """
    if time.monotonic() < _broker_down_until:
        return False
    try:
        await _publish(_publish_web_push, user_id, notification)
        return True
    except SoftTimeLimitExceeded:
        raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
    except Exception as exc:  # including PublishStillRunning
        _pause_if_broker_down(exc)
        logger.error("Could not schedule a web push for user %s (%s)", user_id, exc.__class__.__name__)
        return False


def reset_broker_cooldown() -> None:
    """Lifts the pause after a broker failure (needed by tests so that one test's failure does not silence the others)."""
    global _broker_down_until
    _broker_down_until = 0.0


def _publish_simulation(tournament_game_id: int) -> None:
    """Synchronous publishing of a tournament game simulation task; called in a thread, without retries."""
    simulate_tournament_game_task.apply_async(args=(tournament_game_id,), retry=False)


async def schedule_tournament_simulations(tournament_game_ids: list[int]) -> int:
    """
    Queues bot-vs-bot games (task 15.2). Returns the number published. With an unavailable broker
    the games are not lost: they stay without a result, and the next tournament state request will queue them again.
    """
    published = 0
    for game_id in tournament_game_ids:
        if time.monotonic() < _broker_down_until:
            break
        try:
            await _publish(_publish_simulation, game_id)
            published += 1
        except SoftTimeLimitExceeded:
            raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
        except Exception as exc:
            _pause_if_broker_down(exc)
            logger.error("Could not schedule tournament game %s (%s)", game_id, exc.__class__.__name__)
    return published


def schedule_tournament_simulations_in_background(tournament_game_ids: list[int]) -> asyncio.Task[int] | None:
    """Starts queueing simulations without waiting for it; None - nothing to queue."""
    if not tournament_game_ids:
        return None
    task = asyncio.create_task(schedule_tournament_simulations(tournament_game_ids))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


def _publish_imported_analysis(imported_id: int) -> None:
    """Synchronous publishing of an imported game review task; called in a thread, without retries."""
    analyze_imported_game_task.apply_async(args=(imported_id,), retry=False)


async def schedule_imported_analyses(imported_ids: list[int]) -> int:
    """
    Review of games from other sites (task 24.1). Returns the number published. With an unavailable broker games are not
    lost: the review can be started from the game page, and the import list will show "not reviewed".
    """
    published = 0
    for imported_id in imported_ids:
        if time.monotonic() < _broker_down_until:
            break
        try:
            await _publish(_publish_imported_analysis, imported_id)
            published += 1
        except SoftTimeLimitExceeded:
            raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
        except Exception as exc:
            _pause_if_broker_down(exc)
            logger.error("Could not schedule imported game %s (%s)", imported_id, exc.__class__.__name__)
    return published


def schedule_imported_analyses_in_background(imported_ids: list[int]) -> asyncio.Task[int] | None:
    """Starts queueing import reviews without waiting for it; None - nothing to queue."""
    if not imported_ids:
        return None
    task = asyncio.create_task(schedule_imported_analyses(imported_ids))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


def _publish_mail(to: str, subject: str, body: str) -> None:
    """
    Synchronous publishing of a letter; called in a thread, without publish retries (the task retries delivery). The body
    is sealed (task 39.24): the broker's append-only file must not keep the one-time link in the clear.
    """
    from src.services import mailer

    send_mail_task.apply_async(args=(to, subject, mailer.seal_queued_body(body)), retry=False)


async def schedule_mail(to: str, subject: str, body: str) -> bool:
    """
    Queues a letter for the worker (task 41.1). Awaited by the caller; False - not published (send it directly). A slow
    publish is waited for up to MAIL_OUTCOME_WAIT_S more (task 39.250): its thread may still publish, and a letter sent
    directly meanwhile arrived twice.
    """
    if time.monotonic() < _broker_down_until:
        return False
    try:
        await _publish(_publish_mail, to, subject, body)
        return True
    except SoftTimeLimitExceeded:
        raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
    except PublishStillRunning as slow:
        _pause_if_broker_down(slow)
        try:
            await asyncio.wait_for(asyncio.shield(slow.job), timeout=MAIL_OUTCOME_WAIT_S)
            return True
        except SoftTimeLimitExceeded:
            raise  # the task's time ran out while it waited: no direct send after the soft limit (task 39.98)
        except Exception as exc:
            if slow.job.done() and not slow.job.cancelled() and slow.job.exception() is None:
                return True  # published on the deadline of the wait
            unknown = not slow.job.done()
            logger.error("A slow letter publish %s; it goes directly%s", "did not finish" if unknown else "failed",
                         " (it may arrive twice)" if unknown else "", exc_info=None if unknown else exc)
            return False
    except Exception as exc:
        _pause_if_broker_down(exc)
        logger.error("Could not queue a letter (%s); it goes directly", exc.__class__.__name__)
        return False
