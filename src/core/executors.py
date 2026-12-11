"""
Bounded thread pools by kind of work (task 43.9, cold review 08.12, R-09).

asyncio.to_thread runs everything on the event loop's one default pool: engine work that waits for a free Stockfish,
PGN parsing - and the light work a player is waiting for right now: a password hash at sign-in, publishing a background
task, a letter, a Web Push. When the engine queue filled the default pool, sign-ins and letters waited behind it. The
light work runs on its own small pool (LIGHT) now, so heavy work can never take its threads; the rest stays on the
default pool.

run_light keeps the caller's context variables in the thread, as asyncio.to_thread does (engine_pool and the log context
read them). The pool starts its threads only on first use, so a Celery worker forked after the import is unaffected.
Used by: src/core/security.py (password hashing), src/services/task_dispatch.py (publishing), mailer.py (SMTP),
web_push.py (sending). tests/test_executors.py checks that these use it and that a full default pool does not stall it.
"""

import asyncio
import contextvars
import functools
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

# Threads of the light pool: a few sign-ins, publishes, letters and pushes at once; each is short or has its own timeout.
LIGHT_THREADS = 8

LIGHT = ThreadPoolExecutor(max_workers=LIGHT_THREADS, thread_name_prefix="light")


async def run_light[**P, R](func: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> R:
    """Runs a short blocking call (a hash, a publish, an SMTP send) on the light pool, with the caller's context."""
    loop = asyncio.get_running_loop()
    call = functools.partial(contextvars.copy_context().run, func, *args, **kwargs)
    return await loop.run_in_executor(LIGHT, call)
