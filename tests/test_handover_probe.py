"""
The handover probe's report (scripts/deploy/handover_probe.py, task 39.190) on a log shaped like the real one of the 0.19.77
update (26.12.2026): the old and the new API answer side by side for a moment, the drain is ten "draining" answers, one
probe goes unanswered. It is also the guard of the 0.19.75 lesson: the drain is counted by the value the API reports
("draining"), so a report can no longer find a pause of zero by looking for a value the API never says.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy" / "handover_probe.py"
spec = importlib.util.spec_from_file_location("handover_probe", SCRIPT)
assert spec is not None and spec.loader is not None
probe = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = probe          # dataclasses look their module up there
spec.loader.exec_module(probe)

DRAIN_LINES = [f"{1798285181.4 + 0.5 * i:.1f} ok {'0.19.76' if i == 1 else '0.19.77'} drain=draining" for i in range(10)]
LOG = [
    "1798285180.4 ok 0.19.76 drain=off",
    "1798285180.9 ok 0.19.76 drain=off",
    *DRAIN_LINES,                                   # 181.4 .. 185.9
    "1798285186.4 ok 0.19.77 drain=off",
    "1798285186.9 err URLError",
    "Error response from daemon: something",        # not a probe line
    "1798285188.0 ok 0.19.77 drain=off",
]


def test_the_report_of_a_handover():
    report = probe.build_report(LOG)
    assert (report.probes, report.unanswered, report.skipped_lines) == (15, 1, 1)
    assert report.longest_gap_s == pytest.approx(1.6)              # 186.4 -> 188.0 across the unanswered probe
    assert report.drain_values == {"off": 4, "draining": 10}
    assert report.drain_min_s == pytest.approx(4.5)                # first to last "draining"
    assert report.drain_max_s == pytest.approx(5.5)                # last "off" before to first "off" after
    assert report.versions["0.19.76"] == pytest.approx((1798285180.4, 1798285181.9))
    assert report.versions["0.19.77"] == pytest.approx((1798285181.4, 1798285188.0))
    assert list(report.versions) == ["0.19.76", "0.19.77"]

    text = probe.render(report)
    assert "probes: 15, without an answer: 1, longest gap between answers: 1.6 s" in text
    assert "draining x10" in text
    assert "drain: 10 answers, 11:39:41.4 - 11:39:45.9 UTC; lasted at least 4.5 s, at most 5.5 s" in text


def test_a_drain_is_counted_by_the_value_the_api_reports():
    # The API says "draining" (src/main.py); "on" is no drain value, so a log of "on" lines shows no drain at all.
    assert probe.DRAINING == "draining" and probe.OFF == "off"
    assert probe.build_report([line.replace("draining", "on") for line in LOG]).drain_first is None
    assert "drain: not seen" in probe.render(probe.build_report(["1798285180.4 ok 0.19.76 drain=off"]))


def test_a_drain_at_the_edge_of_the_log_has_no_upper_bound():
    report = probe.build_report(DRAIN_LINES[:3] + ["1798285183.0 ok 0.19.77 drain=off"])
    assert report.drain_min_s == pytest.approx(1.0) and report.drain_max_s is None
    assert "at most unknown" in probe.render(report)


def test_a_second_drain_moves_the_upper_bound():
    report = probe.build_report(["1.0 ok a drain=off", "1.5 ok a drain=draining", "2.0 ok b drain=off",
                                 "2.5 ok b drain=draining", "3.0 ok b drain=off"])
    assert (report.drain_min_s, report.drain_max_s) == (pytest.approx(1.0), pytest.approx(2.0))


def test_a_probe_line():
    assert probe.probe_line(12.34, {"version": "0.19.77", "info": {"drain": "off"}}) == "12.3 ok 0.19.77 drain=off"
    assert probe.probe_line(12.34, error=TimeoutError()) == "12.3 err TimeoutError"
    assert probe.build_report([probe.probe_line(1.0, {"version": "v", "info": {"drain": "draining"}})]).drain_first == 1.0


def test_the_command_reports_a_saved_log(tmp_path, capsys):
    log = tmp_path / "probe.log"
    log.write_text("\n".join(LOG), encoding="utf-8")
    assert probe.main(["report", str(log)]) == 0
    assert "lasted at least 4.5 s, at most 5.5 s" in capsys.readouterr().out
