"""
Every process's database pool fits PostgreSQL's max_connections (task 43.6, cold review 08.12, R-06): the API processes
(WEB_CONCURRENCY x DB_POOL_SIZE + DB_MAX_OVERFLOW), the workers and beat (their own smaller pools, docker-compose.prod.yml
x-worker-db, each process of each worker's concurrency) and the one-off jobs and the backup, with PostgreSQL's reserved
superuser connections - read from the compose file and the settings' defaults, so raising a pool or a concurrency without
raising max_connections fails here. An update runs two APIs side by side (scripts/deploy/update.sh): their steady pools
fit too. And the session limits reach every connection the application opens.
"""

import re
from pathlib import Path

import yaml

from src.core.config import Settings
from src.db import session

COMPOSE = Path(__file__).resolve().parent.parent / "docker-compose.prod.yml"
# PostgreSQL keeps superuser_reserved_connections (3) out of reach; the backup and a one-off job (migrate, puzzles) may
# hold a connection each beside the services.
RESERVED = 3
ONE_OFF = 3


def _default(text: str) -> int:
    """The default of a ${NAME:-value} compose value (or the plain value)."""
    found = re.search(r":-(\d+)\}", text)
    return int(found.group(1) if found else text)


def _budget() -> dict[str, int]:
    """
    The connections each part may hold: api - one API container at its full pools (DB_POOL_SIZE + DB_MAX_OVERFLOW per
    process), api_steady - the same at DB_POOL_SIZE (what a pool keeps open; the overflow opens only under load), others
    - the workers, beat, a one-off job and the reserved ones; limit - max_connections.
    """
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    services = compose["services"]
    defaults = Settings.model_fields
    processes = _default(str(services["api"]["environment"]["WEB_CONCURRENCY"]))
    api = processes * (defaults["DB_POOL_SIZE"].default + defaults["DB_MAX_OVERFLOW"].default)
    worker_env = compose["x-worker-db"]
    worker_pool = int(worker_env["DB_POOL_SIZE"]) + int(worker_env["DB_MAX_OVERFLOW"])
    workers = 0
    for name in ("worker", "worker-simulation", "worker-notify"):
        command = " ".join(services[name]["command"])
        children = _default(re.search(r"--concurrency=(\S+)", command).group(1))
        # Each child: its pool, plus one connection of a task's own NullPool engine (src/worker/tasks.py).
        workers += children * (worker_pool + 1)
    beat = worker_pool
    # The monthly refresh of the Lichess dumps (task 54.8): a long-running service of its own pool.
    refresh_env = services["data-refresh"]["environment"]
    refresh = int(refresh_env["DB_POOL_SIZE"]) + int(refresh_env["DB_MAX_OVERFLOW"])
    db_command = " ".join(str(part) for part in services["db"]["command"])
    limit = _default(re.search(r"max_connections=(\S+)", db_command).group(1))
    return {"api": api, "api_steady": processes * defaults["DB_POOL_SIZE"].default,
            "others": workers + beat + refresh + ONE_OFF + RESERVED, "limit": limit}


def test_every_pool_fits_max_connections():
    budget = _budget()
    needed = budget["api"] + budget["others"]
    assert needed <= budget["limit"], f"pools need {needed} connections, max_connections is {budget['limit']}"


def test_two_apis_of_an_update_fit_with_their_steady_pools():
    """
    An update starts the new API beside the old one and stops the old one once nginx knows the new one: up to
    HEALTH_WAIT_S + NGINX_RESOLVE_WAIT_S + STOP_GRACE_S (scripts/deploy/update.sh), and since 22.12.2026 with games going
    on - before, that overlap came during the drain. The pools of both stay open beside everything else; both bursting to
    their overflow at once would not fit (162 of 120 then) and is not expected: the traffic is split between the two, and
    10 of 120 connections were in use on 22.12.2026. Since task 40.7 (three processes at 12 + 8) the steady pools take
    114 of 120: during the overlap the new API may open 6 connections beyond its permanent ones before PostgreSQL
    refuses one - the old API is stopping then and gives its own back. A pool or a concurrency raised past even this
    fails here.
    """
    budget = _budget()
    needed = 2 * budget["api_steady"] + budget["others"]
    assert needed <= budget["limit"], f"two APIs' steady pools need {needed} connections, max_connections is {budget['limit']}"


def test_the_workers_and_jobs_get_their_limits():
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    services = compose["services"]
    for name in ("worker", "worker-simulation", "worker-notify", "beat"):
        assert services[name]["environment"]["DB_POOL_SIZE"] == "2", name
    assert services["puzzles"]["environment"]["DB_STATEMENT_TIMEOUT_MS"] == "0"
    assert services["puzzles"]["environment"]["DB_IDLE_TX_TIMEOUT_MS"] == "0"


def test_the_session_limits_follow_the_settings(monkeypatch):
    from src.core.config import settings

    monkeypatch.setattr(settings, "DB_STATEMENT_TIMEOUT_MS", 1234)
    assert session.server_settings() == {"statement_timeout": "1234", "lock_timeout": "10000",
                                         "idle_in_transaction_session_timeout": "300000"}


def test_a_limits_refusal_is_told_apart_from_other_database_errors():
    class Driver(Exception):
        def __init__(self, sqlstate: str):
            super().__init__(sqlstate)
            self.sqlstate = sqlstate

    class Wrapped(Exception):
        def __init__(self, orig: BaseException):
            super().__init__("wrapped")
            self.orig = orig

    assert session.db_busy(Wrapped(Driver("55P03")))                 # lock_timeout
    assert session.db_busy(Wrapped(Driver("57014")))                 # statement_timeout
    assert not session.db_busy(Wrapped(Driver("23505")))             # a unique key: a real error
    assert not session.db_busy(ValueError("no database here"))
