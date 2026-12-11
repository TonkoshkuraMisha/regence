"""
The puzzle import must not hold the site back (task 45.20, cold review 08.12). It was the last step of the `migrate`
service, which the API and every worker wait for (`service_completed_successfully`), so a failed import kept the whole
site down. It is its own one-off service `puzzles` now: after the migrations, and nothing waits for it. CI's production
stack job checks it still succeeds and loads rows (`docker compose wait puzzles`).
"""

from pathlib import Path

import yaml

COMPOSE = yaml.safe_load((Path(__file__).resolve().parents[1] / "docker-compose.prod.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]


def _command(name: str) -> str:
    command = SERVICES[name]["command"]
    return " ".join(command) if isinstance(command, list) else command


def test_migrate_does_not_import_puzzles():
    assert "import_puzzles" not in _command("migrate")
    assert "alembic upgrade head" in _command("migrate")


def test_the_puzzle_import_runs_after_the_migrations_and_only_once():
    puzzles = SERVICES["puzzles"]
    assert "scripts.import_puzzles" in _command("puzzles")
    assert puzzles["restart"] == "no"
    assert puzzles["depends_on"]["migrate"]["condition"] == "service_completed_successfully"


def test_no_service_waits_for_the_puzzle_import():
    waiting = sorted(name for name, service in SERVICES.items() if "puzzles" in (service.get("depends_on") or {}))
    assert waiting == []
