"""
What a new password may not be (task 41.30, owner's request of 06.12.2026): one of the most common passwords, or the
player's own name. A password list attack tries exactly these first, and the length rule alone (PASSWORD_MIN_LENGTH,
src/schemas/user.py) lets "password1" and "qwerty123" through.

Applied wherever a password is set: registration (src/api/auth.py), the password change (src/api/auth.py) and the reset
by e-mail link (src/services/email_links.py). Sign-in is not affected: an existing weak password still works, only a new
one is checked. The refusal is ApiError 400 ``password_too_common`` - the client shows its text from the catalogues.

The list is data/security/common_passwords.txt (SecLists, MIT, ATTRIBUTION.md): lowercase, one per line, # comments.
The comparison ignores case and surrounding spaces. The list is read once per process, at API start (src/main.py
lifespan) - a missing file stops the start instead of failing every registration.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from fastapi import status

from src.core.errors import ApiError

COMMON_PASSWORDS_FILE = Path(__file__).resolve().parents[2] / "data" / "security" / "common_passwords.txt"


@cache
def common_passwords() -> frozenset[str]:
    """The refused passwords, lowercased (read once; a missing file is an installation error and raises)."""
    lines = COMMON_PASSWORDS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip() and not line.startswith("#"))


def is_too_common(password: str, username: str | None = None) -> bool:
    """Whether the password is on the common list or is the player's name (both ignoring case)."""
    candidate = password.strip().lower()
    if username and candidate == username.strip().lower():
        return True
    return candidate in common_passwords()


def ensure_acceptable(password: str, username: str | None = None) -> None:
    """Refuses a common password or the player's name as the new password: 400 ``password_too_common``."""
    if is_too_common(password, username):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "password_too_common")
