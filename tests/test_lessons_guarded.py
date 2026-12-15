"""
Every lesson names its guard (task 44.12, item 4; owner decision of 08.12.2026): an entry of "Lessons learned" in
docs/STANDARD.md ends with `Guard:` and either the test files that enforce it, which must exist, or `none` with the reason
no test can. A lesson without that line is one nobody will remember to enforce.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STANDARD = ROOT / "docs" / "STANDARD.md"
SECTION = "#### Lessons learned"
# A lesson entry starts with "- DD.MM.YYYY - "; its continuation lines are indented.
ENTRY = re.compile(r"^- \d{2}\.\d{2}\.\d{4} - ", re.MULTILINE)
# A named test file: a backticked path under tests/ or a frontend test file.
TEST_FILE = re.compile(r"`((?:tests|frontend)/[^`]+?\.(?:py|ts|tsx))`")


def _entries() -> list[str]:
    text = STANDARD.read_text(encoding="utf-8")
    body = text[text.index(SECTION) + len(SECTION) :]
    body = body[: body.index("\n### ")]
    starts = [m.start() for m in ENTRY.finditer(body)]
    return [" ".join(body[a:b].split()) for a, b in zip(starts, [*starts[1:], len(body)], strict=True)]


def test_every_lesson_names_its_guard_or_says_why_there_is_none():
    entries = _entries()
    assert entries, "the Lessons learned section has no entries"
    for entry in entries:
        assert "Guard:" in entry, f"a lesson without its guard line: {entry[:80]}"
        guard = entry.split("Guard:", 1)[1].strip()
        if guard.startswith("none"):
            assert len(guard) > len("none - "), f"a lesson says 'none' without the reason: {entry[:80]}"
            continue
        named = TEST_FILE.findall(guard)
        assert named, f"a guard that names no test file: {entry[:80]}"
        for path in named:
            assert (ROOT / path).is_file(), f"a lesson names a guard that does not exist: {path}"
