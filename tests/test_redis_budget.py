"""
Every process's Redis pool fits both ceilings above it (load test of 01.01.2027, review of #1903):

* Redis's maxclients: each backend process keeps its own client (src/db/redis.py) of up to REDIS_MAX_CONNECTIONS, idle
  connections stay open after a spike, and an update runs two APIs side by side (scripts/deploy/update.sh);
* the process's open-file limit (docker-compose.prod.yml, x-backend ulimits): the Redis pool, the database pool, the
  Stockfish pipes and one file per WebSocket share it. Docker's default of 1024 would run out at about 450 players per
  API process with a cap of 500, and then every accept, connect and spawn fails.

Read from the compose file and the settings' defaults, so raising a cap or a concurrency past a ceiling fails here.
"""

import re
from pathlib import Path

import yaml

from src.core.config import Settings

COMPOSE = Path(__file__).resolve().parent.parent / "docker-compose.prod.yml"
# Redis's default maxclients (the compose command does not change it).
REDIS_MAXCLIENTS = 10000
# Connections outside the clients of src/db/redis.py: Celery's broker and result connections, redis-cli, exporters.
OTHER_CLIENTS = 500
# WebSockets one API process must be able to hold on top of its pools (G-8 is 200 games, about 200 per process).
SOCKETS_PER_PROCESS = 20000
# Files a process holds anyway: the interpreter, libraries, logs, the listening socket, the Stockfish pipes.
BASE_FILES = 256


def _default(text: str) -> int:
    """The default of a ${NAME:-value} compose value (or the plain value)."""
    found = re.search(r":-(\d+)\}", text)
    return int(found.group(1) if found else text)


def _compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def _setting(name: str) -> int:
    return int(Settings.model_fields[name].default)


def test_every_process_pool_fits_redis_maxclients_during_an_update():
    compose = _compose()
    services = compose["services"]
    api_processes = _default(str(services["api"]["environment"]["WEB_CONCURRENCY"]))
    processes = 2 * api_processes  # two APIs side by side during an update
    for name in ("worker", "worker-simulation", "worker-notify"):
        command = " ".join(services[name]["command"])
        processes += _default(re.search(r"--concurrency=(\S+)", command).group(1)) + 1  # the children and the parent
    processes += 2  # beat and data-refresh
    assert "maxclients" not in " ".join(str(part) for part in services["redis"]["command"])
    assert processes * _setting("REDIS_MAX_CONNECTIONS") + OTHER_CLIENTS <= REDIS_MAXCLIENTS


def test_an_api_process_fits_its_open_file_limit():
    nofile = _compose()["x-backend"]["ulimits"]["nofile"]
    budget = (_setting("REDIS_MAX_CONNECTIONS") + _setting("DB_POOL_SIZE") + _setting("DB_MAX_OVERFLOW")
              + SOCKETS_PER_PROCESS + BASE_FILES)
    assert nofile["soft"] == nofile["hard"] >= budget
