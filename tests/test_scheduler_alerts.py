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
