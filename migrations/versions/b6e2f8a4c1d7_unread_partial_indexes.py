"""unread counts: partial indexes of unread notifications and direct messages (task 45.20)

Revision ID: b6e2f8a4c1d7
Revises: a3d7c1e9f5b2
Create Date: 2026-12-15 10:00:00.000000

The bell and the messages badge count a player's unread rows; read notifications and messages are kept, so the plain
user index made the count walk every row a player ever got. The partial indexes hold only the unread ones.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b6e2f8a4c1d7'
down_revision: str | Sequence[str] | None = 'a3d7c1e9f5b2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index('ix_notifications_unread', 'notifications', ['user_id'], unique=False,
                    postgresql_where=sa.text('read_at IS NULL'), sqlite_where=sa.text('read_at IS NULL'))
    op.create_index('ix_direct_messages_unread', 'direct_messages', ['recipient_id'], unique=False,
                    postgresql_where=sa.text('read_at IS NULL AND held IS false'),
                    sqlite_where=sa.text('read_at IS NULL AND held IS 0'))


def downgrade() -> None:
    op.drop_index('ix_direct_messages_unread', table_name='direct_messages')
    op.drop_index('ix_notifications_unread', table_name='notifications')
