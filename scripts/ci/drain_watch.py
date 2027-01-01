"""
The drain as the API itself reports it, for scripts/ci/redeploy_gap.sh (owner decision of 22.12.2026: an update must
not stop play). It asks an API process directly over the stack's network (BASE_URL, the `api` service) every PROBE_S:
through nginx, /health is limited to 30 requests a minute (frontend/nginx.conf, zone health) and answers the rest 429,
which would hide a drain of a few seconds. Prints one line "<ms> <state> <database>" per probe: /health's info.drain
("draining", "off" or "unknown") and its checks.database ("ok" or "unavailable"), or nothing when no API answered (the
old one stopping). scripts/ci/redeploy_store.sh reads the database field: PostgreSQL must never be down while the drain
is off (task 39.222). Runs in a container
of the backend image (httpx), like ws_holder.py; the check reads its log when the update is over.

Each probe runs in its own thread and its line is stamped when the answer came (task 39.231): the state was read at some
moment before that, never after. A probe stamped when it was sent, with the next one waiting for it, made the watcher
blind for a whole drain while one request to the stopping API hung ~6 s (httpx's timeout applies to each phase), and its
late "off" was dated back to the drain's start - train 284 failed "the db was down outside the drain stretch".
"""

import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import httpx

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://api:8000"
PROBE_S = 0.25
# A probe waits no longer than this for an answer: an API that hangs is "no answer", the next probe asks again. Above
# /health's own HEALTH_CHECK_TIMEOUT_S (2 s, src/main.py): a database check that hangs while PostgreSQL restarts still
# comes back as "unavailable" instead of a blank line redeploy_store.sh could not judge.
ANSWER_TIMEOUT_S = 5.0
# Probes in flight at most: a probe every PROBE_S that may wait up to ANSWER_TIMEOUT_S per phase.
MAX_IN_FLIGHT = 64


def state(http: httpx.Client) -> str:
    """The drain state and the database check one API process reports ("draining ok"), or "" when none answered."""
    try:
        report = http.get("/health").json()
        info, checks = report.get("info", {}), report.get("checks", {})
    except (httpx.HTTPError, ValueError, AttributeError):
        return ""
    if not isinstance(info, dict) or not isinstance(checks, dict):
        return ""
    drain, database = info.get("drain", ""), checks.get("database", "")
    return f"{drain} {database}".strip()


def probe_line(make_client: Callable[[], httpx.Client], clock: Callable[[], float] = time.time) -> str:
    """One probe: "<ms> <state>", the time taken once the answer came (or the request gave up)."""
    with make_client() as http:
        answer = state(http)
    return f"{int(clock() * 1000)} {answer}"


def watch() -> None:
    """
    Probes for ever, every PROBE_S, each in its own thread and connection, so one that hangs on the stopping API does not
    hold the next ones back; lines are printed as the answers come.
    """
    printing = threading.Lock()

    def one() -> None:
        line = probe_line(lambda: httpx.Client(base_url=BASE_URL, timeout=ANSWER_TIMEOUT_S))
        with printing:
            print(line, flush=True)

    with ThreadPoolExecutor(max_workers=MAX_IN_FLIGHT) as pool:
        while True:
            pool.submit(one)
            time.sleep(PROBE_S)


if __name__ == "__main__":
    watch()
