"""archive players flag and ranked-player indexes (task 29.2)

The players of the masters' archive were recognised by the password marker "!historical_archive_no_login!" (copied in
three modules); they get an explicit users.is_archive flag, set here from that marker, and a CHECK that an archive
player is also a non-playing (is_bot) row. Leaderboards get one partial index per rating category over ranked players
(src/services/player_kinds.py ranked_players), so bot and archive rows are not in them.

Revision ID: b5e2c8f1a7d3
Revises: f7b3d9e1a5c2
Create Date: 2026-11-28 18:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b5e2c8f1a7d3'
down_revision: str | Sequence[str] | None = 'f7b3d9e1a5c2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ARCHIVE_PASSWORD_MARKER = "!historical_archive_no_login!"
CATEGORIES = ("bullet", "blitz", "rapid", "classical")
RANKED_PLAYERS_WHERE = ("is_bot IS false AND is_cheater IS false AND deleted_at IS NULL "
                        "AND deletion_requested_at IS NULL")


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('users', sa.Column('is_archive', sa.Boolean(), server_default='false', nullable=False))
    op.execute(sa.text("UPDATE users SET is_archive = true, is_bot = true WHERE hashed_password = :marker")
               .bindparams(marker=ARCHIVE_PASSWORD_MARKER))
    op.create_check_constraint('ck_users_archive_is_bot', 'users', 'NOT is_archive OR is_bot')
    for category in CATEGORIES:
        op.create_index(f'ix_users_ranked_{category}', 'users', [f'{category}_rating'], unique=False,
                        postgresql_where=sa.text(RANKED_PLAYERS_WHERE))


def downgrade() -> None:
    """Downgrade schema."""
    for category in CATEGORIES:
        op.drop_index(f'ix_users_ranked_{category}', table_name='users', postgresql_where=sa.text(RANKED_PLAYERS_WHERE))
    op.drop_constraint('ck_users_archive_is_bot', 'users', type_='check')
    op.drop_column('users', 'is_archive')
