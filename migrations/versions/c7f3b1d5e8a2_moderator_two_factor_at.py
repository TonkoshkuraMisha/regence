"""users.moderator_two_factor_at: the two-step setup the owner endorsed when appointing a moderator (task 39.1)

Moderator powers count only while the player's current two-step setup is the endorsed one. Existing moderators start
with none endorsed: the owner runs scripts/make_moderator.py again for each of them once they have two-step sign-in on.

Revision ID: c7f3b1d5e8a2
Revises: b6e2a9c4d7f1
Create Date: 2026-12-03 23:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c7f3b1d5e8a2'
down_revision: str | Sequence[str] | None = 'b6e2a9c4d7f1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('moderator_two_factor_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'moderator_two_factor_at')
