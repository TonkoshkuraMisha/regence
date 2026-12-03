"""
Test helper: a moderator who acts - the role, two-step sign-in on and that very setup endorsed by the owner
(tasks 35.13 and 39.1, src/services/two_factor.py). One place, so a change of the rule changes every test's moderator.
"""

from datetime import UTC, datetime

from src.models.user import User

# When the test moderator turned two-step sign-in on (any fixed moment; the endorsement copies it).
TWO_STEP_ON = datetime(2026, 12, 1, tzinfo=UTC)
# Constructor fields of an acting moderator: User(username=..., **ACTING_MODERATOR).
ACTING_MODERATOR = {"is_moderator": True, "totp_enabled_at": TWO_STEP_ON, "moderator_two_factor_at": TWO_STEP_ON}


def make_acting_moderator(user: User) -> None:
    """Turns an existing test player into an acting moderator; the caller commits."""
    for field, value in ACTING_MODERATOR.items():
        setattr(user, field, value)
