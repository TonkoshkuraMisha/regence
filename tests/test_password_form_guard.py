"""
Guard for task 41.21 (production, 06.12: Chrome filled the new e-mail field of the settings with the player's name): a
client file with a field that takes the account password (autocomplete "current-password") also names the account for
the password manager - the hidden AccountNameField (frontend/src/components/settings/AccountNameField.tsx) or a visible
field marked autocomplete "username", as on the sign-in form. Without one, Chrome takes the nearest field before the
password for the username. Which form inside the file carries it is checked by the component tests
(Settings.test.tsx, KidModeSection.test.tsx); this guard catches a new file with such a field.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "frontend" / "src"
ACCOUNT_PASSWORD = "current-password"
ACCOUNT_NAME_MARKS = ("<AccountNameField", 'autoComplete="username"')


def _offenders() -> list[str]:
    found = []
    for path in sorted(ROOT.rglob("*.tsx")):
        if "__tests__" in path.parts or ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        if ACCOUNT_PASSWORD in text and not any(mark in text for mark in ACCOUNT_NAME_MARKS):
            found.append(path.relative_to(ROOT).as_posix())
    return found


def test_every_account_password_field_comes_with_the_account_name():
    assert _offenders() == []


def test_the_guard_sees_the_files_it_guards():
    # The guard reads real files: if the forms moved, a guard that finds no password field proves nothing.
    with_password = [p for p in ROOT.rglob("*.tsx") if "__tests__" not in p.parts
                     and ACCOUNT_PASSWORD in p.read_text(encoding="utf-8")]
    names = {p.name for p in with_password}
    assert {"AuthModal.tsx", "Settings.tsx", "KidModeSection.tsx", "TwoStepSection.tsx"} <= names
