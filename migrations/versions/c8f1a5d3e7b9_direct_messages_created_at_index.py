"""direct messages: index on created_at for the anonymisation of a deleted account (task 39.72)

Revision ID: c8f1a5d3e7b9
Revises: b6e2f8a4c1d7
Create Date: 2026-12-15 10:40:00.000000

The anonymisation rewrites the messages created since the account's registration; without an index on created_at its
walk began at the table's first row and, on a large table, ran into the statement timeout every day.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c8f1a5d3e7b9'
down_revision: str | Sequence[str] | None = 'b6e2f8a4c1d7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(op.f('ix_direct_messages_created_at'), 'direct_messages', ['created_at'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_direct_messages_created_at'), table_name='direct_messages')
