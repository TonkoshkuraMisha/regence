"""
The per-file coverage floors of the risk zones (task 43.17, scripts/dev/coverage_floor.py): a module under its floor
fails, a module missing from the report fails, every floor holding passes; every listed module exists in src.
"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("coverage_floor", ROOT / "scripts" / "dev" / "coverage_floor.py")
coverage_floor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(coverage_floor)


def _report(**percent: float) -> dict:
    return {"files": {name: {"summary": {"percent_covered": value}} for name, value in percent.items()}}


def test_every_floor_holding_passes():
    floors = {"src/a.py": 90.0, "src/b.py": 95.0}
    assert coverage_floor.shortfalls(_report(**{"src/a.py": 90.0, "src/b.py": 99.9}), floors) == []


def test_a_module_under_its_floor_fails():
    problems = coverage_floor.shortfalls(_report(**{"src/a.py": 89.9}), {"src/a.py": 90.0})
    assert len(problems) == 1 and "under its floor" in problems[0]


def test_a_module_missing_from_the_report_fails():
    problems = coverage_floor.shortfalls(_report(), {"src/gone.py": 90.0})
    assert len(problems) == 1 and "not in the coverage report" in problems[0]


def test_windows_paths_in_the_report_are_read_too():
    assert coverage_floor.shortfalls(_report(**{"src\\a.py": 95.0}), {"src/a.py": 90.0}) == []


def test_every_listed_risk_module_exists():
    missing = [module for module in coverage_floor.FLOORS if not (ROOT / module).is_file()]
    assert missing == []
