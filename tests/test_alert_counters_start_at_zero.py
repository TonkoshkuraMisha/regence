"""
Guard (task 43.7, a training run of the alerts on 16.12.2026): every counter an alert watches through increase() has a
series at 0 as soon as its module is imported. A labelled prometheus_client counter has no series until .labels() is
called, so it is born at 1 with its first event; increase() needs an earlier sample to rise from, so that first event -
for RegenceEnginePoolBusy and RegenceGameRecordFailing, the whole incident - never paged. Found by querying every alert's
metrics in Grafana Cloud: both had no series at all in production.
"""

import re
from pathlib import Path

import yaml
from prometheus_client import REGISTRY

import src.core.observability  # noqa: F401  # registers the API's metrics
import src.services.engine_pool  # noqa: F401  # registers the engine pool's metrics

ROOT = Path(__file__).resolve().parent.parent
INCREASE = re.compile(r"increase\(\s*([a-z_:]+)")


def _increase_metrics() -> set[str]:
    rules = yaml.safe_load((ROOT / "ops/prometheus/alerts.yml").read_text(encoding="utf-8"))
    return {name for group in rules["groups"] for rule in group["rules"] if "alert" in rule
            for name in INCREASE.findall(rule["expr"])}


def _exported_samples() -> set[str]:
    return {sample.name for metric in REGISTRY.collect() for sample in metric.samples}


def test_alerts_watch_counters_through_increase():
    assert {"regence_engine_busy_total", "regence_game_record_failures_total"} <= _increase_metrics()


def test_every_counter_an_increase_alert_watches_exports_a_zero_series_from_the_start():
    missing = sorted(_increase_metrics() - _exported_samples())
    assert missing == [], f"call .labels(...) for every label value at import, so the series starts at 0: {missing}"
