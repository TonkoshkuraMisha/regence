"""users: avatar codes up to 32 characters for the bundled avatar sets (task 48.30)

Revision ID: b4d7e2a9c1f3
Revises: 06e21628ab3d
Create Date: 2026-12-22 04:00:00.000000

The avatar code grows from "wN-3" (a Lewis piece, task 18.4) to "<set>.<item>-<background>", for example
"notionists.24-7" (src/services/avatars.py). Widening a varchar is a change of the catalogue only in PostgreSQL: the table
is not rewritten, so the lock is momentary. Every stored code stays valid. The downgrade cannot keep the long codes in
eight characters: it clears them first (those players get the avatar chosen by their name, as before they chose one).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b4d7e2a9c1f3'
down_revision: str | Sequence[str] | None = '06e21628ab3d'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A type change ships in the same release only when the previous release runs on the new schema unchanged
# (tests/test_migrations_expand_only.py; docs/ARCHITECTURE.md, "Expand, then contract").
CONTRACT: str = (
    "The column only grows: every stored code still fits and no table is rewritten. The previous release runs on it "
    "unchanged after a rollback. Its server passes the avatar through as an opaque string (src/api/profile.py, "
    "src/api/messages.py, services/account.py, direct_messages.py, feed.py) and still saves only its own short codes "
    "('wN-3'). Its client draws a code it does not know as the avatar computed from the player's name "
    "(PlayerAvatar.avatarCode), as before a player chose one."
)


def upgrade() -> None:
    op.alter_column('users', 'avatar', existing_type=sa.String(length=8), type_=sa.String(length=32),
                    existing_nullable=True)


def downgrade() -> None:
    op.execute("UPDATE users SET avatar = NULL WHERE length(avatar) > 8")
    op.alter_column('users', 'avatar', existing_type=sa.String(length=32), type_=sa.String(length=8),
                    existing_nullable=True)
