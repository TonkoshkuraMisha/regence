"""direct messages: index on created_at for the anonymisation of a deleted account (task 39.72)

Revision ID: c8f1a5d3e7b9
Revises: b6e2f8a4c1d7
Create Date: 2026-12-15 10:40:00.000000

The anonymisation rewrites the messages created since the account's registration; without an index on created_at its
walk began at the table's first row and, on a large table, ran into the statement timeout every day. The index is built concurrently: messages keep flowing meanwhile.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c8f1a5d3e7b9'
down_revision: str | Sequence[str] | None = 'b6e2f8a4c1d7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Built CONCURRENTLY outside the migration's transaction, so sending messages is not blocked while a large table is
    # indexed (review of #1136). A build that failed half-way leaves an INVALID index, which IF NOT EXISTS would keep:
    # it is dropped first. The autocommit block commits the migrations run before it (Alembic's documented behaviour).
    with op.get_context().autocommit_block():
        op.drop_index(op.f('ix_direct_messages_created_at'), table_name='direct_messages', if_exists=True,
                      postgresql_concurrently=True)
        op.create_index(op.f('ix_direct_messages_created_at'), 'direct_messages', ['created_at'], unique=False,
                        postgresql_concurrently=True)


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(op.f('ix_direct_messages_created_at'), table_name='direct_messages', if_exists=True,
                      postgresql_concurrently=True)
