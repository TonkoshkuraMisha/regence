"""
The API container's health check with self-healing (task 43.8, cold review 08.12, R-08).

Docker's restart policy restarts a container that exits, never one that is merely "unhealthy": a worker process hung in
an endless loop or a deadlock kept the site down until someone noticed. This check, run by Docker every interval
(docker-compose.prod.yml, api.healthcheck), asks two things:

* /health/live - the process answers at all. RESTART_AFTER failures in a row (a minute at the 10 s interval, well past a
  normal start) send SIGTERM to PID 1 (uvicorn): it shuts down gracefully, the container exits and `restart:
  unless-stopped` starts a fresh one. The count lives in FAILURES_FILE inside the container, so it resets with it.
* /health/ready - PostgreSQL and Redis answer: the exit code Docker reports (web waits for a healthy API). A database or
  Redis outage only marks the API unhealthy - restarting it would not help, so readiness never triggers a restart.
"""

import os
import signal
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path

LIVE_URL = "http://127.0.0.1:8000/health/live"
READY_URL = "http://127.0.0.1:8000/health/ready"
# Seconds a probe waits for an answer (Docker's own timeout for the whole check is longer).
TIMEOUT_S = 3
# Failed liveness probes in a row before the API is restarted.
RESTART_AFTER = 6
FAILURES_FILE = Path("/tmp/api_live_failures")  # noqa: S108 - the container's own /tmp, reset with the container


def answers(url: str) -> bool:
    """Whether the URL answers 2xx within TIMEOUT_S."""
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:  # noqa: S310 - a fixed local URL
            status: int = response.status
            return 200 <= status < 300
    except OSError:
        return False


def _failures(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def check(probe: Callable[[str], bool] = answers, kill: Callable[[int, int], None] = os.kill,
          path: Path = FAILURES_FILE) -> int:
    """One run of the check: counts liveness failures, restarts the API after RESTART_AFTER, returns Docker's exit code."""
    live = probe(LIVE_URL)
    failures = 0 if live else _failures(path) + 1
    path.write_text(str(failures), encoding="utf-8")
    if failures >= RESTART_AFTER:
        print(f"api_healthcheck: /health/live failed {failures} times in a row; restarting the API", file=sys.stderr)
        kill(1, signal.SIGTERM)
    return 0 if live and probe(READY_URL) else 1


if __name__ == "__main__":
    sys.exit(check())
