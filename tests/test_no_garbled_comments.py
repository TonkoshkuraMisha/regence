"""
Guard (task 48.13, step 84): no client comment carries the debris of an old bulk rewrite - a comment marker repeated
inside a comment (`//     // text`) or a line of code pasted after its own comment marker (`code;  //     code;`).
Seven such lines stood in the Chess960 board and the problem-report form until step 84; rule 6 of CLAUDE.md asks for
comments the owner can read. Source: every `*.ts` / `*.tsx` file under frontend/src.
"""

import re
from pathlib import Path

CLIENT = Path(__file__).resolve().parent.parent / "frontend" / "src"
# A comment marker followed by spaces and a second marker, or a statement end followed by a marker and indentation.
GARBLED = re.compile(r"//\s{2,}//|;\s+//\s{4,}\S")


def test_client_comments_are_not_garbled():
    found = [
        f"{path.relative_to(CLIENT)}:{number}"
        for path in sorted(CLIENT.rglob("*.ts*"))
        if path.suffix in {".ts", ".tsx"}
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if GARBLED.search(line)
    ]
    assert not found, f"garbled comments: {found}"
