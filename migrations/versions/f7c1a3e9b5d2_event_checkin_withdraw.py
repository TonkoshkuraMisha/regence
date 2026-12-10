"""custom tournaments: check-in, late entry, withdrawal (task 47.4)

Revision ID: f7c1a3e9b5d2
Revises: e5b9f3d7a2c4
Create Date: 2026-12-11 00:30:00.000000

A custom tournament may ask its players to confirm presence before the start (only they are paired in round one), take
late entries until a round of its choice, and let a player leave: before the start the seat is freed, after it the
player gets no new pairing and keeps their results.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f7c1a3e9b5d2'
down_revision: str | Sequence[str] | None = 'e5b9f3d7a2c4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('events', sa.Column('checkin_minutes', sa.Integer(), server_default='0', nullable=False))
    op.add_column('events', sa.Column('late_rounds', sa.Integer(), server_default='0', nullable=False))
    op.add_column('arena_players', sa.Column('checked_in_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('arena_players', sa.Column('withdrawn_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('arena_players', 'withdrawn_at')
    op.drop_column('arena_players', 'checked_in_at')
    op.drop_column('events', 'late_rounds')
    op.drop_column('events', 'checkin_minutes')
