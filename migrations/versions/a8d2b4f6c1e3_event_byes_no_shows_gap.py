"""custom tournaments: requested byes, no-shows in a row, the pause between rounds (task 47.4b)

Revision ID: a8d2b4f6c1e3
Revises: f7c1a3e9b5d2
Create Date: 2026-12-11 01:30:00.000000

A player of a custom Swiss may sit out a round for half a point (at most two per tournament); two no-shows in a row
withdraw a player; the organiser may set a pause between rounds.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a8d2b4f6c1e3'
down_revision: str | Sequence[str] | None = 'f7c1a3e9b5d2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('arena_players', sa.Column('skip_round', sa.Integer(), nullable=True))
    op.add_column('arena_players', sa.Column('requested_byes', sa.Integer(), server_default='0', nullable=False))
    op.add_column('arena_players', sa.Column('missed_in_row', sa.Integer(), server_default='0', nullable=False))
    op.add_column('arenas', sa.Column('next_round_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('events', sa.Column('round_gap_s', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('events', 'round_gap_s')
    op.drop_column('arenas', 'next_round_at')
    op.drop_column('arena_players', 'missed_in_row')
    op.drop_column('arena_players', 'requested_byes')
    op.drop_column('arena_players', 'skip_round')
