"""
Guard for task 48.8: every dialog of the client keeps the keyboard. A file that renders role="dialog" (or
"alertdialog") must call useDialogFocus (frontend/src/components/ui/useDialogFocus.ts) - focus inside on open, Tab round
inside a modal one, focus back to the opener on close. Without it a keyboard or screen-reader user falls out of the
sign-in window onto the page underneath and loses their place when it closes. The shared Modal calls the hook, so a
dialog built on Modal needs nothing more. Tests are free to render what they like.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "frontend" / "src"
DIALOG = re.compile(r"""role=(?:"|\{['"])(?:alert)?dialog\b""")
HOOK_CALL = "useDialogFocus("


def _dialog_files_without_the_hook() -> list[str]:
    missing = []
    for path in sorted(ROOT.rglob("*.tsx")):
        if "__tests__" in path.parts or path.name.endswith(".test.tsx"):
            continue
        text = path.read_text(encoding="utf-8")
        if DIALOG.search(text) and HOOK_CALL not in text:
            missing.append(path.relative_to(ROOT).as_posix())
    return missing


def test_every_dialog_keeps_the_keyboard():
    assert _dialog_files_without_the_hook() == [], (
        "a role=dialog without useDialogFocus (build it on components/ui/Modal or call the hook): "
        f"{_dialog_files_without_the_hook()}")


def test_the_guard_sees_each_way_of_writing_the_role():
    for markup in ('<div role="dialog">', "<div role={'dialog'}>", '<div role="alertdialog">'):
        assert DIALOG.search(markup), markup
    assert not DIALOG.search('<div role="dialogue-box">')
