"""
The server's own latency targets after a load test (task 40.7, launch gate G-8): at least 99% of moves processed within
MOVE_TARGET_S (50 ms) and at least 99% of event-loop wake-ups within LOOP_TARGET_S (20 ms), read from the API's
Prometheus histograms - regence_ws_action_seconds{action="make_move"} and regence_event_loop_lag_seconds (summed over
the uvicorn processes by /metrics) - not from the client, whose numbers include its own network and machine.

    # inside the api container: a snapshot before the load, the load, then the check of what the load added
    python -m scripts.loadtest.slo_check --save /tmp/before.prom
    python scripts/loadtest/ws_load.py --base-url http://web --tokens /tmp/tokens.json --games 200
    python -m scripts.loadtest.slo_check --before /tmp/before.prom

Both targets sit on bucket edges of the histograms (0.05 and 0.02), so "share within the target" is exact, not
interpolated. Exit code 1 if a target is missed (--report-only: always 0, for a CI run on a weaker machine than the
server the targets are meant for).
"""

import argparse
import sys
import urllib.request

from prometheus_client.parser import text_string_to_metric_families

MOVE_METRIC, MOVE_TARGET_S = "regence_ws_action_seconds", 0.05
LOOP_METRIC, LOOP_TARGET_S = "regence_event_loop_lag_seconds", 0.02
# The share of observations that must be within the target (p99).
REQUIRED_SHARE = 0.99
METRICS_URL = "http://127.0.0.1:8000/metrics"


def buckets(text: str, metric: str, labels: dict[str, str] | None = None) -> dict[float, float]:
    """Cumulative bucket counts of one histogram (le -> count), summed over series that match the labels."""
    counts: dict[float, float] = {}
    for family in text_string_to_metric_families(text):
        if family.name != metric:
            continue
        for sample in family.samples:
            if not sample.name.endswith("_bucket"):
                continue
            if any(sample.labels.get(k) != v for k, v in (labels or {}).items()):
                continue
            le = float(sample.labels["le"])
            counts[le] = counts.get(le, 0.0) + sample.value
    return counts


def share_within(after: dict[float, float], before: dict[float, float], target_s: float) -> tuple[float, int]:
    """The share of the observations added since `before` that are within target_s, and how many were added."""
    total = after.get(float("inf"), 0.0) - before.get(float("inf"), 0.0)
    within = after.get(target_s, 0.0) - before.get(target_s, 0.0)
    return (within / total if total > 0 else 1.0), int(total)


def check(after_text: str, before_text: str = "") -> list[tuple[str, float, int, bool]]:
    """(name, share within target, observations, met) for the move latency and the event-loop lag."""
    rows = []
    for name, metric, labels, target in (("move processing <= 50 ms", MOVE_METRIC, {"action": "make_move"}, MOVE_TARGET_S),
                                         ("event-loop lag <= 20 ms", LOOP_METRIC, None, LOOP_TARGET_S)):
        share, count = share_within(buckets(after_text, metric, labels), buckets(before_text, metric, labels), target)
        rows.append((name, share, count, count > 0 and share >= REQUIRED_SHARE))
    return rows


def _fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=10) as res:  # noqa: S310 - the API's own metrics address
        return res.read().decode()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=METRICS_URL, help="the API's /metrics")
    parser.add_argument("--save", help="only save the current metrics to this file (the snapshot before the load)")
    parser.add_argument("--before", help="the snapshot taken before the load")
    parser.add_argument("--report-only", action="store_true", help="print the result, exit 0 even if a target is missed")
    args = parser.parse_args()
    text = _fetch(args.url)
    if args.save:
        with open(args.save, "w", encoding="utf-8") as fh:
            fh.write(text)
        return
    before = ""
    if args.before:
        with open(args.before, encoding="utf-8") as fh:
            before = fh.read()
    rows = check(text, before)
    for name, share, count, met in rows:
        print(f"{'ok    ' if met else 'MISSED'}  {name}: {share:.2%} of {count} (target {REQUIRED_SHARE:.0%})")
    sys.exit(0 if args.report_only or all(met for *_, met in rows) else 1)


if __name__ == "__main__":
    main()
