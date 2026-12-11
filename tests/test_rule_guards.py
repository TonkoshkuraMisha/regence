"""
The registry of rule guards (docs/RULE_GUARDS.md, task 43.17): every numbered rule of CLAUDE.md sections 2 and 5 has a
row - a guard or "not guarded" with the reason - and every file a row names as a guard exists, so the table never
points at a test that was renamed or deleted.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLAUDE = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
REGISTRY = (ROOT / "docs" / "RULE_GUARDS.md").read_text(encoding="utf-8")


def _numbered_rules(section: str) -> list[str]:
    """The numbers of the rules ("1.", "2." ...) in a CLAUDE.md section, as "<section>.<n>"."""
    start = CLAUDE.index(f"## {section}.")
    end = CLAUDE.find("\n## ", start + 1)
    body = CLAUDE[start:end if end != -1 else None]
    return [f"{section}.{n}" for n in re.findall(r"^(\d+)\. \*\*", body, re.MULTILINE)]


def test_every_numbered_rule_has_a_row():
    rules = _numbered_rules("2") + _numbered_rules("5")
    assert len(rules) >= 10
    rows = set(re.findall(r"^\| (\d+\.\d+) ", REGISTRY, re.MULTILINE))
    assert not set(rules) - rows, f"rules without a row in docs/RULE_GUARDS.md: {sorted(set(rules) - rows)}"


def test_every_named_guard_exists():
    named = set(re.findall(r"`((?:tests|frontend|\.github)/[^`\s]+)`", REGISTRY))
    assert named
    missing = sorted(path for path in named if not (ROOT / path).exists())
    assert not missing, f"docs/RULE_GUARDS.md names guards that do not exist: {missing}"
