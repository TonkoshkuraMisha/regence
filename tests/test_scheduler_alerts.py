"""
The scheduler's heartbeat and Redis memory as metrics with alerts (task 43.7, cold review 08.12, R-07): beat sends
beat_heartbeat every minute on the notify queue, a worker records the moment, /metrics shows its age and Redis's used
memory, and ops/prometheus/alerts.yml fires RegenceBeatStopped and RegenceRedisMemoryHigh (their runbooks are checked by
tests/test_alert_runbooks.py).
"""

from pathlib import Path

import yaml

from src.core import observability
from src.db import redis as redis_module
from src.worker import tasks
from src.worker.celery_app import NOTIFY_QUEUE, celery_app

ROOT = Path(__file__).resolve().parent.parent


def test_beat_sends_the_heartbeat_every_minute_on_the_light_queue():
    entry = celery_app.conf.beat_schedule["beat-heartbeat"]
    assert entry["task"] == "beat_heartbeat"
    assert entry["schedule"].minute == set(range(60))
    assert celery_app.conf.task_routes["beat_heartbeat"] == {"queue": NOTIFY_QUEUE}


async def test_the_metric_shows_the_heartbeat_age_and_a_missing_one_as_very_old(monkeypatch):
    await observability.refresh_scheduler_and_redis(now=1_000_000.0)
    assert observability.BEAT_LAST_TICK_AGE._value.get() == 1_000_000.0          # never ran

    await tasks._beat_heartbeat_async(999_900.0)
    await observability.refresh_scheduler_and_redis(now=1_000_000.0)
    assert observability.BEAT_LAST_TICK_AGE._value.get() == 100.0


async def test_the_metric_shows_redis_memory(monkeypatch):
    async def info(section):
        assert section == "memory"
        return {"used_memory": 123456789, "maxmemory": 629145600}

    monkeypatch.setattr(redis_module.redis_client, "info", info, raising=False)
    await observability.refresh_scheduler_and_redis(now=1.0)
    assert observability.REDIS_USED_MEMORY._value.get() == 123456789.0
    assert observability.REDIS_MAX_MEMORY._value.get() == 629145600.0


def test_the_alerts_watch_these_metrics():
    rules = {rule["alert"]: rule for group in yaml.safe_load((ROOT / "ops/prometheus/alerts.yml").read_text(
        encoding="utf-8"))["groups"] for rule in group["rules"] if "alert" in rule}
    assert "regence_beat_last_tick_age_seconds" in rules["RegenceBeatStopped"]["expr"]
    assert "regence_redis_used_memory_bytes" in rules["RegenceRedisMemoryHigh"]["expr"]
    assert "regence_redis_maxmemory_bytes" in rules["RegenceRedisMemoryHigh"]["expr"]
    # Without a cap the alert above is silent; this one covers it (independent review of #854).
    assert rules["RegenceRedisNoMemoryCap"]["expr"] == "max(regence_redis_maxmemory_bytes) == 0"


# --- Task 43.7: the disk, the host's memory and the WAL archive ------------------------------------------------------

def test_archiving_fails_while_the_last_failure_is_newer_than_the_last_success():
    from datetime import UTC, datetime

    early, late = datetime(2026, 12, 15, 10, tzinfo=UTC), datetime(2026, 12, 15, 11, tzinfo=UTC)
    assert observability.archive_failing(None, None) is False              # nothing archived yet, nothing failed
    assert observability.archive_failing(late, early) is False             # failed once, succeeded since
    assert observability.archive_failing(early, late) is True              # failing now
    assert observability.archive_failing(None, early) is True              # never succeeded


async def test_the_metric_shows_a_failing_archive_and_its_recovery(monkeypatch):
    from datetime import UTC, datetime

    early, late = datetime(2026, 12, 15, 10, tzinfo=UTC), datetime(2026, 12, 15, 11, tzinfo=UTC)
    readings = iter([(early, late), (late, early)])

    async def archiver_times():
        return next(readings)

    monkeypatch.setattr(observability, "_archiver_times", archiver_times)
    await observability.refresh_wal_archive()
    assert observability.WAL_ARCHIVE_FAILING._value.get() == 1.0
    await observability.refresh_wal_archive()
    assert observability.WAL_ARCHIVE_FAILING._value.get() == 0.0


async def test_an_unreadable_archive_status_counts_as_failing(monkeypatch, caplog):
    """Cold audit 16.12, #7: a read that kept failing left the gauge at its last value, so a broken archive could never
    alert. Unknown now counts as failing (the alert's `for: 10m` absorbs a blip) and is logged as a warning."""
    async def unreadable():
        raise RuntimeError("permission denied for view pg_stat_archiver")

    observability.WAL_ARCHIVE_FAILING.set(0.0)
    monkeypatch.setattr(observability, "_archiver_times", unreadable)
    with caplog.at_level("WARNING", logger=observability.logger.name):
        await observability.refresh_wal_archive()
    assert observability.WAL_ARCHIVE_FAILING._value.get() == 1.0
    assert "WAL archive status unreadable" in caplog.text


def test_the_disk_memory_and_archive_alerts_read_collected_metrics():
    rules = {rule["alert"]: rule for group in yaml.safe_load((ROOT / "ops/prometheus/alerts.yml").read_text(
        encoding="utf-8"))["groups"] for rule in group["rules"] if "alert" in rule}
    assert rules["RegenceWalArchiveFailing"]["expr"] == "max(regence_wal_archive_failing) == 1"
    assert "node_filesystem_avail_bytes" in rules["HostDiskSpaceLow"]["expr"]
    assert "node_memory_MemAvailable_bytes" in rules["HostMemoryLow"]["expr"]
    # The host metrics come from the agent's collectors: without them both alerts would never fire.
    alloy = (ROOT / "ops/alloy/config.alloy").read_text(encoding="utf-8")
    assert '"filesystem"' in alloy and '"meminfo"' in alloy


def test_every_job_an_alert_names_is_a_job_the_agent_sends():
    # The host exporter's targets bring their own job ("integrations/unix"), which beats the scrape's job_name: the host
    # alerts (job="node") matched no series on the first day in Grafana Cloud (15.12.2026). Every job an alert reads
    # must be set by the agent - by a scrape's job_name with targets of our own, or by an explicit relabel rule.
    import re

    alerts = (ROOT / "ops/prometheus/alerts.yml").read_text(encoding="utf-8")
    alloy = (ROOT / "ops/alloy/config.alloy").read_text(encoding="utf-8")
    wanted = set(re.findall(r'job="([^"]+)"', alerts))
    assert wanted == {"regence", "node", "nginx"}
    relabelled = set(re.findall(r'target_label\s*=\s*"job"\s*\n\s*replacement\s*=\s*"([^"]+)"', alloy))
    # prometheus.scrape "regence" and "nginx" (TD-38) list their targets themselves, so their job_name holds.
    own_targets = {"regence", "nginx"}
    assert wanted <= relabelled | own_targets
    assert "targets         = discovery.relabel.host.output" in alloy
