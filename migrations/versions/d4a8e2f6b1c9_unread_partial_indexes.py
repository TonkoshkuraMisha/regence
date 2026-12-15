"""unread partial indexes (task 45.20)

The unread counters behind every page's badges (notifications.unread_count, direct_messages.unread_total and the
per-sender counts) filtered all of a player's rows by read_at IS NULL through the plain user_id / recipient_id index:
a count read every notification or message the player ever received. One partial index per counter, over the unread
rows only (src/models/social.py UNREAD_*_WHERE), keeps the count small however long the history grows.

Revision ID: d4a8e2f6b1c9
Revises: a3d7c1e9f5b2
Create Date: 2026-12-15 10:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd4a8e2f6b1c9'
down_revision: str | Sequence[str] | None = 'a3d7c1e9f5b2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNREAD_NOTIFICATIONS_WHERE = "read_at IS NULL"
UNREAD_MESSAGES_WHERE = "read_at IS NULL AND held IS false"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index('ix_notifications_unread', 'notifications', ['user_id'], unique=False,
                    postgresql_where=sa.text(UNREAD_NOTIFICATIONS_WHERE),
                    sqlite_where=sa.text(UNREAD_NOTIFICATIONS_WHERE))
    op.create_index('ix_direct_messages_unread', 'direct_messages', ['recipient_id', 'sender_id'], unique=False,
                    postgresql_where=sa.text(UNREAD_MESSAGES_WHERE), sqlite_where=sa.text(UNREAD_MESSAGES_WHERE))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_direct_messages_unread', table_name='direct_messages',
                  postgresql_where=sa.text(UNREAD_MESSAGES_WHERE), sqlite_where=sa.text(UNREAD_MESSAGES_WHERE))
    op.drop_index('ix_notifications_unread', table_name='notifications',
                  postgresql_where=sa.text(UNREAD_NOTIFICATIONS_WHERE), sqlite_where=sa.text(UNREAD_NOTIFICATIONS_WHERE))
