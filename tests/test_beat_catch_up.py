"""
A scheduled task missed while beat was down is run once when beat is back (review 2, F-15).

Beat keeps the last run of each entry in its schedule file; the proof here is that the file outlives the container (a
named volume the unprivileged user owns, the health check reading the same path), that beat writes it after every task,
and that a cron entry whose time passed since its persisted last run is due at once.
"""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from celery.schedules import crontab

from src.worker.celery_app import celery_app

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE_DIR = "/var/lib/regence-beat"


def test_the_schedule_file_lives_on_a_volume_the_health_check_reads():
    compose = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
    beat = compose["services"]["beat"]
    assert f"--schedule={SCHEDULE_DIR}/celerybeat-schedule" in beat["command"]
    assert f"beat_state:{SCHEDULE_DIR}" in beat["volumes"] and "beat_state" in compose["volumes"]
    assert f"glob.glob('{SCHEDULE_DIR}/celerybeat-schedule*')" in beat["healthcheck"]["test"][-1]


def test_the_image_gives_the_schedule_directory_to_the_unprivileged_user():
    # A new named volume copies the owner of the directory it is mounted on; root's would refuse the write.
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    run = dockerfile[dockerfile.index("RUN useradd"):dockerfile.index("USER regence")]     # before the switch to the user
    assert re.search(rf"mkdir -p [^\n]*{SCHEDULE_DIR}", run)
    assert re.search(rf"chown -R regence:regence [^\n]*{SCHEDULE_DIR}", run)


def test_beat_writes_the_file_after_every_task_and_never_drops_a_missed_one():
    assert celery_app.conf.beat_sync_every == 1
    assert celery_app.conf.beat_cron_starting_deadline is None


def test_a_nightly_task_missed_while_beat_was_down_is_due_at_once():
    nightly = crontab(hour=4, minute=13)
    nightly.nowfun = lambda: datetime(2026, 12, 17, 9, 0, tzinfo=UTC)          # beat is back at 09:00
    due, _ = nightly.is_due(datetime(2026, 12, 16, 4, 13, tzinfo=UTC))      # the last run was yesterday's 04:13
    assert due
    ran_today, _ = nightly.is_due(datetime(2026, 12, 17, 4, 13, tzinfo=UTC) + timedelta(seconds=1))
    assert not ran_today                                                    # today's run already happened: no repeat
