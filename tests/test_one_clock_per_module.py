"""
Guard (cold audit 30.12.2026, task 39.236, bug class 7 "time outside the clock"): a module that has its own clock - a
top-level def _now() or a wall_clock = ... - reads the time only through it, and so does a module that reads another
module's clock (USES_CLOCK). The ladder session took started_at from time.time while the save's check read the
substitutable clock, and the tournament simulation stamped claims and games with datetime.now beside tournaments._now:
a test (or a replaced time source) moved one reading and not the other.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
# Modules with no clock of their own that read another module's (the clock they use).
USES_CLOCK = {"src/services/tournament_simulation.py": "tournaments._now"}
DIRECT = re.compile(r"datetime\.now\(|datetime\.utcnow\(|\btime\.time\(\)")
OWN_CLOCK = re.compile(r"^def _now\(|^wall_clock = ", re.M)


def _clock_lines(lines: list[str]) -> set[int]:
    """The lines that define the clock itself (the body of _now, the wall_clock assignment), 0-based."""
    inside = set()
    for i, line in enumerate(lines):
        if line.startswith("wall_clock = "):
            inside.add(i)
        if line.startswith("def _now("):
            j = i + 1
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
                inside.add(j)
                j += 1
    return inside


def test_a_module_with_a_clock_reads_the_time_only_through_it():
    found = []
    for path in sorted(SRC.rglob("*.py")):
        name = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        if not OWN_CLOCK.search(text) and name not in USES_CLOCK:
            continue
        lines = text.splitlines()
        clock = _clock_lines(lines)
        found += [f"{name}:{i + 1}" for i, line in enumerate(lines)
                  if i not in clock and DIRECT.search(line) and not line.lstrip().startswith("#")]
    assert found == [], "read the module's clock (_now / wall_clock / USES_CLOCK) instead of the system time in: " + \
        ", ".join(found)


def test_every_module_of_uses_clock_exists():
    assert all((ROOT / name).is_file() for name in USES_CLOCK)
