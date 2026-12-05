"""Child accounts: forget e-mail addresses not bound by the guardian code, and their pending links (task 39.2)

Before task 39.2 a child could bind their own address with the account password, and a Google sign-up under 16 kept
the child's Google address; the guardian's club consent letters went there. From now on only the guardian code binds
that address (src/api/account.py), so an address bound earlier cannot be trusted as the guardian's: it is cleared on
every account with a guardian code, and the still unused address-confirmation and club-consent links of those accounts
are spent. The guardian binds their address again in Settings with the guardian code. No downgrade: the cleared
addresses are not kept anywhere.

Revision ID: d8a4c2e6f9b3
Revises: c7f3b1d5e8a2
Create Date: 2026-12-03 23:30:00.000000
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd8a4c2e6f9b3'
down_revision: str | Sequence[str] | None = 'c7f3b1d5e8a2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GUARDED = "SELECT id FROM users WHERE kid_guardian_hash IS NOT NULL"
# The data change, in order (a test runs these same statements: tests/test_email_links.py).
STATEMENTS = (
    "UPDATE email_tokens SET used_at = CURRENT_TIMESTAMP "
    f"WHERE used_at IS NULL AND purpose IN ('verify', 'club') AND user_id IN ({_GUARDED})",
    "UPDATE users SET email = NULL WHERE kid_guardian_hash IS NOT NULL AND email IS NOT NULL",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Nothing to restore: the addresses were not trusted and are not kept."""
