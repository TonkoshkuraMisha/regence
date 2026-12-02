# --- FILE: src/services/legal.py ---
"""
Consent to the terms at registration (task 23.1): which version of the documents ("Terms of use", "Community Rules" and
"Privacy", client pages /terms, /rules and /privacy) is in force now and how the player's consent is recorded.

TERMS_VERSION is the edition date of the documents. It changes with every edit of their meaning. Consent is stored in
users.terms_version and users.terms_accepted_at; archive players from PGN and bots do not have it (NULL). The check is
enabled by the REQUIRE_TERMS_CONSENT setting (src/core/config.py): tests and closed environments may disable it.

Re-acceptance (task 36.4, the terms page promises it): a player whose mark is older than TERMS_VERSION (or who registered
before consent was recorded) gets consent_outdated = true in GET /profile/me; the client then shows the new edition and
records the answer with POST /account/accept-terms (accept_current). Until then the site keeps working: the old edition
stays in force for that player, and the player may instead delete the account in Settings -> My data.

Age (the owner's decision of 24.11.2026, the default age of digital consent in the GDPR): the site is for players aged 16
and over, confirmed by the consent checkbox; no date of birth is collected. A player under 16 registers only in kid mode
(src/services/kid_mode.py), with a parent's or guardian's consent and a guardian code (require_guardian).
"""

from datetime import UTC, datetime

from src.core.errors import ApiError
from src.models.user import User

# The edition of the documents the new player agrees to (a date in the format YYYY-MM-DD).
# 2026-12-02 (task 36.4): the privacy summary now lists push, network addresses, logs, mail, Patreon matching, imports,
# clubs and children - a change of meaning, so every player is asked again.
TERMS_VERSION = "2026-12-02"


def require_consent(accepted: bool, required: bool) -> None:
    """Registration refusal without consent (400 terms_not_accepted) if the check is enabled by the setting."""
    if required and not accepted:
        raise ApiError(400, "terms_not_accepted")


def require_guardian(under_16: bool, guardian_consent: bool, guardian_code: str | None) -> None:
    """A player under 16 needs the guardian's consent and a guardian code, otherwise 400 guardian_consent_required."""
    if under_16 and not (guardian_consent and guardian_code):
        raise ApiError(400, "guardian_consent_required")


def consent_outdated(user: User, required: bool) -> bool:
    """Whether the player must accept the current edition: the check is on, a real player, and the mark is not current."""
    return required and not (user.is_bot or user.is_archive) and user.terms_version != TERMS_VERSION


def accept_current(user: User, now: datetime | None = None) -> None:
    """Records the player's acceptance of the current edition (re-acceptance, POST /account/accept-terms)."""
    record_consent(user, True, now)


def record_consent(user: User, accepted: bool, now: datetime | None = None) -> None:
    """Records the consent mark in the new player; without consent (check disabled) the fields stay empty."""
    if not accepted:
        return
    user.terms_version = TERMS_VERSION
    user.terms_accepted_at = now or datetime.now(UTC)
