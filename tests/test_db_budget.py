"""
Every process's database pool fits PostgreSQL's max_connections (task 43.6, cold review 08.12, R-06): the API processes
(WEB_CONCURRENCY x DB_POOL_SIZE + DB_MAX_OVERFLOW), the workers and beat (their own smaller pools, docker-compose.prod.yml
x-worker-db, each process of each worker's concurrency) and the one-off jobs and the backup, with PostgreSQL's reserved
superuser connections - read from the compose file and the settings' defaults, so raising a pool or a concurrency without
raising max_connections fails here. And the session limits reach every connection the application opens.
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


def test_every_pool_fits_max_connections():
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    services = compose["services"]
    defaults = Settings.model_fields
    api_pool = defaults["DB_POOL_SIZE"].default + defaults["DB_MAX_OVERFLOW"].default
    api = _default(str(services["api"]["environment"]["WEB_CONCURRENCY"])) * api_pool
    worker_env = compose["x-worker-db"]
    worker_pool = int(worker_env["DB_POOL_SIZE"]) + int(worker_env["DB_MAX_OVERFLOW"])
    workers = 0
    for name in ("worker", "worker-simulation", "worker-notify"):
        command = " ".join(services[name]["command"])
        workers += _default(re.search(r"--concurrency=(\S+)", command).group(1)) * worker_pool
    beat = worker_pool
    db_command = " ".join(str(part) for part in services["db"]["command"])
    limit = _default(re.search(r"max_connections=(\S+)", db_command).group(1))
    needed = api + workers + beat + ONE_OFF + RESERVED
    assert needed <= limit, f"pools need {needed} connections, max_connections is {limit}"


def test_the_workers_and_jobs_get_their_limits():
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    services = compose["services"]
    for name in ("worker", "worker-simulation", "worker-notify", "beat"):
        assert services[name]["environment"]["DB_POOL_SIZE"] == "2", name
    for name in ("migrate", "puzzles"):
        assert services[name]["environment"]["DB_STATEMENT_TIMEOUT_MS"] == "0", name


def test_the_session_limits_follow_the_settings(monkeypatch):
    from src.core.config import settings

    monkeypatch.setattr(settings, "DB_STATEMENT_TIMEOUT_MS", 1234)
    assert session.server_settings() == {"statement_timeout": "1234", "lock_timeout": "10000",
                                         "idle_in_transaction_session_timeout": "300000"}
