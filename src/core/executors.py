"""
Bounded thread pools by kind of work (task 43.9, cold review 08.12, R-09).

asyncio.to_thread runs everything on the event loop's one default pool: engine work that waits for a free Stockfish,
PGN parsing - and the light work a player is waiting for right now: a password hash at sign-in, publishing a background
task, a letter, a Web Push. When the engine queue filled the default pool, sign-ins and letters waited behind it. The
light work has pools of its own now, so heavy work can never take their threads, and split by how long it holds one
(the review of #810): HASHING for password hashes (as many threads as security.PASSWORD_HASH_CONCURRENCY lets in), so a
few slow push endpoints or a broker outage can never make a sign-in wait; NETWORK for publishes, SMTP and pushes, each
bounded by its own timeout. The rest stays on the default pool.

run_hashing / run_network / submit_network keep the caller's context variables in the thread, as asyncio.to_thread does (engine_pool and
the log context read them). A pool starts its threads only on first use: nothing in a Celery worker's parent process
submits to them before the fork (its only hook starts the metrics server), so every child gets fresh pools - keep it so.
Used by: src/core/security.py (hashing), src/services/task_dispatch.py (publishing), mailer.py (SMTP), web_push.py
(sending). tests/test_executors.py checks that these use them and that a busy pool does not stall another.
"""

import asyncio
import contextvars
import functools
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

# Password hashes at once: security.PASSWORD_HASH_CONCURRENCY lets in this many, so a hash never waits for a thread.
HASHING_THREADS = 2
# Publishes, letters and pushes at once: a user's push goes to up to web_push.MAX_SUBSCRIPTIONS browsers in parallel, each
# with its own timeout.
NETWORK_THREADS = 16

HASHING = ThreadPoolExecutor(max_workers=HASHING_THREADS, thread_name_prefix="hashing")
NETWORK = ThreadPoolExecutor(max_workers=NETWORK_THREADS, thread_name_prefix="network")


async def _run[**P, R](pool: ThreadPoolExecutor, func: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
    loop = asyncio.get_running_loop()
    call = functools.partial(contextvars.copy_context().run, func, *args, **kwargs)
    return await loop.run_in_executor(pool, call)


async def run_hashing[**P, R](func: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> R:
    """A password hash or check, on its own pool, with the caller's context."""
    return await _run(HASHING, func, *args, **kwargs)


async def run_network[**P, R](func: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> R:
    """A short blocking network call (a publish, an SMTP send, a push), on its own pool, with the caller's context."""
    return await _run(NETWORK, func, *args, **kwargs)


def submit_network[**P, R](func: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> Future[R]:
    """
    run_network's call as a plain future, for a caller that may withdraw it: Future.cancel() takes a call the pool has
    not started out of its queue at once (cancelling an awaiting task only asks, on the loop's next turn - meanwhile a
    freed thread may start it; task_dispatch._publish, task 39.250).
    """
    return NETWORK.submit(functools.partial(contextvars.copy_context().run, func, *args, **kwargs))
