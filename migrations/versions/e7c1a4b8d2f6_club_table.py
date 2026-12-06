"""club table for an outside site: the coach's key hash and the guardian's consent per member (task 41.34)

Revision ID: e7c1a4b8d2f6
Revises: d8f2b6a4c1e9
Create Date: 2026-12-06 21:30:00.000000

Nullable columns only (an expand step): an older release never reads or writes them, and null means "no key" and
"no consent" - the safe state.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e7c1a4b8d2f6'
down_revision: str | Sequence[str] | None = 'd8f2b6a4c1e9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("clubs", sa.Column("table_key_hash", sa.String(length=64), nullable=True))
    op.add_column("clubs", sa.Column("table_key_created_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("club_members", sa.Column("table_consent_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("club_members", "table_consent_at")
    op.drop_column("clubs", "table_key_created_at")
    op.drop_column("clubs", "table_key_hash")
