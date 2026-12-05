"""the owner's script actions in the moderation audit log (gate G-9)

Revision ID: c5e2a8f4d1b7
Revises: a7c3e9d1f5b2
Create Date: 2026-12-05 06:10:00.000000

The owner's scripts (scripts/make_moderator.py, reset_two_factor.py, reset_guardian_code.py, verify_coach.py) now add a
row to moderation_actions (src/models/moderation.OWNER_ACTIONS), so the action CHECK constraint widens - an expand step
only: an older release never writes the new values and still reads every row.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c5e2a8f4d1b7'
down_revision: str | Sequence[str] | None = 'a7c3e9d1f5b2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Snapshots of the value sets at the time of the migration (afterwards the sets live in the model).
REPORT_ACTIONS = ("dismiss", "warn", "chat_ban", "mark_cheater", "clear_cheater", "accept", "hide", "release",
                  "grant_sponsor", "overturn")
OWNER_ACTIONS = ("appoint_mod", "revoke_mod", "reset_2fa", "reset_guardian", "verify_coach", "unverify_coach")
NAME = "ck_moderation_actions_action"


def _check(values: tuple[str, ...]) -> str:
    return "action IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.drop_constraint(NAME, "moderation_actions", type_="check")
    op.create_check_constraint(NAME, "moderation_actions", _check(REPORT_ACTIONS + OWNER_ACTIONS))


def downgrade() -> None:
    owner = ", ".join(f"'{v}'" for v in OWNER_ACTIONS)
    op.execute(f"DELETE FROM moderation_actions WHERE action IN ({owner})")
    op.drop_constraint(NAME, "moderation_actions", type_="check")
    op.create_check_constraint(NAME, "moderation_actions", _check(REPORT_ACTIONS))
