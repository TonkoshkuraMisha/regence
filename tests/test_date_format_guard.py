"""
Guard for task 49.10: dates and numbers become text only in frontend/src/i18n/format.ts. A screen that formats on its
own drifts from the others and, called without a locale (a bare toLocaleString()), shows the browser's language on a
page in the site's other language - the defect of the custom tournament pages this guard was added with. A new way to
show a date is a new style in DATE_STYLES there; a screen calls useI18n().date / .number or formatDate / formatNumber.
Tests are free to use anything.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "frontend" / "src"
FORMATTER = "i18n/format.ts"
DIRECT = re.compile(r"\.toLocale(?:Date|Time)?String\(|\bIntl\.(?:DateTimeFormat|NumberFormat|RelativeTimeFormat)\b"
                    r"|from\s+['\"]date-fns(?:/[\w-]+)?['\"]")


def _offenders() -> list[str]:
    found = []
    for path in sorted(ROOT.rglob("*.ts*")):
        name = path.relative_to(ROOT).as_posix()
        if path.suffix not in (".ts", ".tsx") or "__tests__" in path.parts or name == FORMATTER:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if DIRECT.search(line):
                found.append(f"{name}:{number}: {line.strip()}")
    return found


def test_dates_and_numbers_are_formatted_in_one_module():
    assert _offenders() == [], f"format through i18n/format.ts (a style of DATE_STYLES) instead: {_offenders()}"


def test_the_guard_sees_each_kind_of_direct_formatting():
    for line in ("new Date(x).toLocaleString()", "d.toLocaleDateString('uk')", "n.toLocaleString(language)",
                 "new Intl.DateTimeFormat(language, {})", "new Intl.NumberFormat('en')",
                 "import {format} from 'date-fns';", "import {uk} from 'date-fns/locale';"):
        assert DIRECT.search(line), line
    assert not DIRECT.search("date(game.played_at, 'date')")
