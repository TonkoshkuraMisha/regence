"""
Guard for task 46.10 (I-3 - I-8, "errors of actions are a notice, not window.alert"): the client never calls the
browser's alert. It blocks the page, ignores the site's look and language direction, and in some WebViews and installed
apps never appears. A failed action shows a notice at the bottom of the screen (services/failures.ts: showFailure,
pushFailure); a question goes through services/confirm.ts (test_confirm_guard.py). Tests are free to spy on alert.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "frontend" / "src"
BROWSER_ALERT = re.compile(r"\bwindow\.alert\b|(?<![\w.])alert\(")


def _offenders() -> list[str]:
    found = []
    for path in sorted(ROOT.rglob("*.ts*")):
        if path.suffix not in (".ts", ".tsx") or "__tests__" in path.parts or ".test." in path.name:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if BROWSER_ALERT.search(line.split("//", 1)[0]):
                found.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()}")
    return found


def test_the_client_never_calls_the_browsers_alert():
    assert _offenders() == [], f"show a notice with showFailure / pushFailure (services/failures.ts) instead: {_offenders()}"


def test_the_guard_sees_both_spellings():
    assert BROWSER_ALERT.search("window.alert(text)") and BROWSER_ALERT.search("    alert('x');")
    assert not BROWSER_ALERT.search("const alertMock = vi.fn();") and not BROWSER_ALERT.search("onAlert(x)")
