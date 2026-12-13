"""
Small operations settings from the cold audit of 13.12 (task 39.77), each pinned so it does not drift back:
- src/core/config.py: the database address quotes the user and the password, so a password with "@", "/" or "#" does
  not break the address at start;
- docker-compose.yml (development): PostgreSQL and Redis are published on 127.0.0.1 only;
- .github/workflows/ci.yml: the token is read-only and every job has a time limit.
"""

import re
from pathlib import Path

from sqlalchemy.engine import make_url

from src.core.config import Settings

ROOT = Path(__file__).resolve().parents[1]


def test_the_database_address_survives_a_password_with_url_characters():
    settings = Settings(POSTGRES_USER="re@gence", POSTGRES_PASSWORD="p@ss/w#rd:1", POSTGRES_SERVER="db",
                        POSTGRES_PORT=5432, POSTGRES_DB="regence_db")
    url = make_url(settings.async_database_url)
    assert (url.username, url.password, url.host, url.port, url.database) == (
        "re@gence", "p@ss/w#rd:1", "db", 5432, "regence_db")


def test_development_databases_listen_on_the_loopback_only():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    ports = re.findall(r'^\s*-\s*"([^"]+)"\s*$', compose, re.MULTILINE)
    assert ports, "docker-compose.yml publishes no ports - update this guard"
    assert all(port.startswith("127.0.0.1:") for port in ports), ports


def test_ci_token_is_read_only_and_every_job_has_a_time_limit():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"^permissions:\n  contents: read$", ci, re.MULTILINE)
    jobs = ci[ci.index("\njobs:\n"):]
    names = re.findall(r"^  ([a-z][a-z0-9-]*):$", jobs, re.MULTILINE)
    limits = re.findall(r"^    timeout-minutes: \d+$", jobs, re.MULTILINE)
    assert names and len(limits) == len(names), (names, limits)
