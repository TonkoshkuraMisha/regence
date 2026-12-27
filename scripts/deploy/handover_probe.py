# --- FILE: scripts/deploy/handover_probe.py ---
"""
The handover probe of an update (task 39.190): how long new games paused while scripts/deploy/update.sh replaced the API,
measured from inside the server's network, and the report read from its saved log.

    # before update.sh: a probe container on the compose network (the image of the API that serves now)
    docker run -d --rm --name deploy-probe --network regence_default --entrypoint python \
        regence-backend:latest scripts/deploy/handover_probe.py probe
    # after update.sh: save the log FIRST (--rm deletes it with the container), then stop and report
    docker logs deploy-probe > /tmp/probe-<version>.log 2>&1
    docker stop deploy-probe
    python3 scripts/deploy/handover_probe.py report /tmp/probe-<version>.log

probe - asks the API's own GET http://api:8000/health every PROBE_INTERVAL_S seconds over a new connection, so while the
two API containers of the handover run, Docker's DNS lets the probe see both; nginx limits /health per address, so a probe
through nginx would be blind. One line per probe: "<epoch> ok <version> drain=<off|draining|unknown>" (the drain value
of the health answer, src/main.py) or "<epoch> err <exception name>" when no answer came within PROBE_TIMEOUT_S.

report - reads such a log (lines in any other shape are skipped and counted) and prints: the probes, how many got no
answer, the longest gap between two answers, each version with its first and last answer (the old API and the new one
answer side by side for a moment), each drain value with its count, and the drain's bounds - from its first to its last
"draining" answer (the least it lasted) and from the last "off" before it to the first "off" after it (the most). The
drain value is counted exactly as the API reports it: the 0.19.75 report counted "drain=on", which the API never says,
and published a pause of "at most 0.2 s" for a real 1.5-2.5 s (lesson in docs/STANDARD.md). Standard library only: the
report runs with the host's python3, the probe inside the API image.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

# The API's own health endpoint inside the compose network (service `api`, port 8000): not through nginx.
HEALTH_URL = "http://api:8000/health"
# How often the probe asks, s: the drain lasts a few seconds, so half a second resolves it to about one sample.
PROBE_INTERVAL_S = 0.5
# How long one probe waits for its answer, s: longer than an answer of a healthy API, shorter than two intervals.
PROBE_TIMEOUT_S = 2.0
# The drain value of a health answer while new games are refused (src/main.py, _drain_state).
DRAINING = "draining"
# The drain value while new games start.
OFF = "off"


def probe_line(started: float, body: Mapping[str, Any] | None = None, error: BaseException | None = None) -> str:
    """One log line: an answer's version and drain, or the name of the error that left the probe without an answer."""
    if error is not None or body is None:
        return f"{started:.1f} err {type(error).__name__ if error is not None else 'NoBody'}"
    info = body.get("info") or {}
    return f"{started:.1f} ok {body.get('version')} drain={info.get('drain')}"


def probe(url: str = HEALTH_URL) -> None:  # pragma: no cover - a loop against the live API, run only on the server
    """Asks url every PROBE_INTERVAL_S until stopped, printing one line per probe (flushed, for docker logs)."""
    while True:
        started = time.time()
        try:
            with urllib.request.urlopen(url, timeout=PROBE_TIMEOUT_S) as answer:
                line = probe_line(started, json.load(answer))
        except Exception as exc:  # every failure of one probe is a line "err"; the next probe asks again
            line = probe_line(started, error=exc)
        print(line, flush=True)
        time.sleep(max(0.0, PROBE_INTERVAL_S - (time.time() - started)))


@dataclass
class Sample:
    """One parsed probe: when it was sent, and the answer's version and drain (None - no answer)."""

    at: float
    version: str | None
    drain: str | None


@dataclass
class Report:
    """What a probe log says about one handover (see the module docstring)."""

    probes: int = 0
    unanswered: int = 0
    skipped_lines: int = 0
    longest_gap_s: float = 0.0
    # version -> (first answer, last answer), in the order the versions first answered.
    versions: dict[str, tuple[float, float]] = field(default_factory=dict)
    drain_values: Counter[str] = field(default_factory=Counter)
    # Times of the first and the last "draining" answer, and of the last "off" before and the first "off" after them.
    drain_first: float | None = None
    drain_last: float | None = None
    off_before: float | None = None
    off_after: float | None = None

    @property
    def drain_min_s(self) -> float:
        """The least the drain lasted: from its first to its last answer (0 for one answer, or none)."""
        return (self.drain_last - self.drain_first) if self.drain_first is not None and self.drain_last is not None else 0.0

    @property
    def drain_max_s(self) -> float | None:
        """The most it lasted: between the "off" answers around it; None when the log does not hold both of them."""
        if self.drain_first is None or self.off_before is None or self.off_after is None:
            return None
        return self.off_after - self.off_before


def parse(lines: Iterable[str]) -> tuple[list[Sample], int]:
    """The samples of a probe log in their order, and the number of lines that are not probe lines."""
    samples: list[Sample] = []
    skipped = 0
    for raw in lines:
        parts = raw.split()
        try:
            at = float(parts[0])
        except (IndexError, ValueError):
            skipped += 1
            continue
        if len(parts) == 4 and parts[1] == "ok" and parts[3].startswith("drain="):
            samples.append(Sample(at, parts[2], parts[3].removeprefix("drain=")))
        elif len(parts) >= 2 and parts[1] == "err":
            samples.append(Sample(at, None, None))
        else:
            skipped += 1
    return samples, skipped


def build_report(lines: Iterable[str]) -> Report:
    """The report of a probe log (the rules are in the module docstring)."""
    samples, skipped = parse(lines)
    report = Report(probes=len(samples), skipped_lines=skipped)
    last_answer: float | None = None
    for sample in samples:
        if sample.version is None:
            report.unanswered += 1
            continue
        if last_answer is not None:
            report.longest_gap_s = max(report.longest_gap_s, sample.at - last_answer)
        last_answer = sample.at
        first, _ = report.versions.get(sample.version, (sample.at, sample.at))
        report.versions[sample.version] = (first, sample.at)
        drain = sample.drain or "None"
        report.drain_values[drain] += 1
        if drain == DRAINING:
            report.drain_first = sample.at if report.drain_first is None else report.drain_first
            report.drain_last = sample.at
            report.off_after = None     # a drain again after an "off": the bound is the "off" after the last one
        elif drain == OFF:
            if report.drain_first is None:
                report.off_before = sample.at
            elif report.off_after is None:
                report.off_after = sample.at
    return report


def _clock(at: float) -> str:
    """An epoch as UTC HH:MM:SS.s, the way the deploy comments quote it."""
    return time.strftime("%H:%M:%S", time.gmtime(at)) + f".{int(at * 10) % 10}"


def render(report: Report) -> str:
    """The report as the lines posted on a release pull request."""
    out = [f"probes: {report.probes}, without an answer: {report.unanswered}, "
           f"longest gap between answers: {report.longest_gap_s:.1f} s"]
    if report.skipped_lines:
        out.append(f"lines that are not probes (skipped): {report.skipped_lines}")
    for version, (first, last) in report.versions.items():
        out.append(f"version {version}: answered {_clock(first)} - {_clock(last)} UTC")
    out.append("drain values: " + ", ".join(f"{value} x{count}" for value, count in sorted(report.drain_values.items())))
    if report.drain_first is None:
        out.append("drain: not seen")
    else:
        most = f"{report.drain_max_s:.1f} s" if report.drain_max_s is not None else "unknown (the log does not hold both ends)"
        out.append(f"drain: {report.drain_values[DRAINING]} answers, {_clock(report.drain_first)} - "
                   f"{_clock(report.drain_last or report.drain_first)} UTC; "
                   f"lasted at least {report.drain_min_s:.1f} s, at most {most}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    """probe (runs until stopped) or report <log>; the exit code."""
    parser = argparse.ArgumentParser(description="The handover probe of an update and its report (DEPLOY.md).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe", help="ask the API's /health twice a second, one line per probe")
    report_cmd = commands.add_parser("report", help="read a saved probe log")
    report_cmd.add_argument("log", help="the log saved with docker logs before the probe container was stopped")
    args = parser.parse_args(argv)
    if args.command == "probe":  # pragma: no cover - the live loop
        probe()
        return 0
    with open(args.log, encoding="utf-8", errors="replace") as log:
        print(render(build_report(log)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
