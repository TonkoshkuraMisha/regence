"""
Guard for task 48.9: the client asks for confirmation only through services/confirm.ts (our own window,
components/ui/ConfirmHost.tsx). The browser's window.confirm blocks the page, ignores the site's look and in some
WebViews and installed apps never appears - the action then silently does nothing. Only services/confirm.ts may name it,
as the fallback for a component rendered alone in a unit test. Tests are free to spy on it.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "frontend" / "src"
ALLOWED = "services/confirm.ts"
BROWSER_CONFIRM = re.compile(r"\bwindow\.confirm\b|(?<![\w.])confirm\(")


def _offenders() -> list[str]:
    found = []
    for path in sorted(ROOT.rglob("*.ts*")):
        name = path.relative_to(ROOT).as_posix()
        if path.suffix not in (".ts", ".tsx") or "__tests__" in path.parts or ".test." in path.name or name == ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            code = line.split("//", 1)[0]
            if BROWSER_CONFIRM.search(code):
                found.append(f"{name}:{number}: {line.strip()}")
    return found


def test_confirmation_goes_through_our_own_window():
    assert _offenders() == [], f"ask with confirmAction (services/confirm.ts) instead: {_offenders()}"


def test_the_guard_sees_the_browser_window():
    assert BROWSER_CONFIRM.search("if (window.confirm(t('x'))) go();")
    assert BROWSER_CONFIRM.search("if (confirm('Delete?')) go();")
    assert not BROWSER_CONFIRM.search("await confirmAction(t('x'))")
    assert not BROWSER_CONFIRM.search("const ok = await props.confirm(message);")
