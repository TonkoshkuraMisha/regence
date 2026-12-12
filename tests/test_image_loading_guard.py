"""
Guard for task 48.15: every <img> of the client says how it loads. A list of portraits or piece-set previews loads
lazily (loading="lazy" decoding="async": off-screen images wait, the page does not fetch what nobody sees); a board
piece, the logo and the avatars next to the board load at once (loading="eager": a piece must be there when the board
is, and when it is dragged). The attribute comes first, right after <img, so this check can read a tag whose other
attributes hold arrow functions (onError={(e) => ...}).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "frontend" / "src"
WITHOUT_LOADING = re.compile(r"<img(?!\s+loading=\"(?:lazy|eager)\")\b")


def _offenders() -> list[str]:
    found = []
    for path in sorted(ROOT.rglob("*.tsx")):
        if "__tests__" in path.parts or ".test." in path.name:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if WITHOUT_LOADING.search(line):
                found.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()}")
    return found


def test_every_image_says_how_it_loads():
    assert _offenders() == [], f'start each <img with loading="lazy" (lists) or loading="eager" (board): {_offenders()}'


def test_the_guard_reads_both_forms():
    assert WITHOUT_LOADING.search('<img src={x} alt=""/>')
    assert not WITHOUT_LOADING.search('<img loading="lazy" decoding="async" src={x}/>')
    assert not WITHOUT_LOADING.search('<img loading="eager"')
    assert WITHOUT_LOADING.search('<img loading="auto" src={x}/>')
