"""
Guard (cold audit 30.12.2026, task 39.235): no code of src/ calls str.isdigit() alone. It also passes superscripts and
other Unicode digits ("\u00b2", "\u0663"), and int() of "\u00b2" raises - a refusal became a 500 (tournament participants;
the same shape was in game ids of a query and in attachment references). Text that names a record goes through
src.core.public_ids.numeric_id; any other check says isascii() and isdigit() on the same line.
"""

import re
from pathlib import Path

from src.core.public_ids import MAX_NUMERIC_ID, numeric_id

SRC = Path(__file__).resolve().parent.parent / "src"
BARE = re.compile(r"\.isdigit\(\)")


def test_no_bare_isdigit_in_src():
    found = [
        f"{path.relative_to(SRC.parent).as_posix()}:{number}"
        for path in sorted(SRC.rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if BARE.search(line) and "isascii()" not in line
    ]
    assert found == [], "use public_ids.numeric_id or isascii() and isdigit() in: " + ", ".join(found)


def test_numeric_id_takes_only_an_ascii_number_of_the_integer_range():
    assert numeric_id("42") == 42 and numeric_id(42) == 42 and numeric_id(str(MAX_NUMERIC_ID)) == MAX_NUMERIC_ID
    for text in ("\u00b2", "\u0663", "\uff11", "", " 1", "-1", "1.0", "abc", str(MAX_NUMERIC_ID + 1)):
        assert numeric_id(text) is None, text
