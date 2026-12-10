"""custom tournaments: the events table (task 47.1)

Revision ID: d4a8e2c6f1b3
Revises: c3f7a1d9e5b2
Create Date: 2026-12-10 22:00:00.000000

Owner decision of 10.12.2026 (docs/owner-decisions/README.md, section 15): any player may organise a tournament. Its
games run in an arena row of its own; this table holds the organiser, the name, the audience and the participant cap.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd4a8e2c6f1b3'
down_revision: str | Sequence[str] | None = 'c3f7a1d9e5b2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('arena_id', sa.Integer(), nullable=False),
        sa.Column('organizer_id', sa.Integer(), nullable=True),
        sa.Column('title', sa.String(length=60), nullable=False),
        sa.Column('description', sa.String(length=1000), server_default='', nullable=False),
        sa.Column('audience', sa.String(length=16), server_default='open', nullable=False),
        sa.Column('max_players', sa.Integer(), nullable=False),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("audience IN ('open')", name='ck_events_audience'),
        sa.ForeignKeyConstraint(['arena_id'], ['arenas.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organizer_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('arena_id'),
    )
    op.create_index(op.f('ix_events_organizer_id'), 'events', ['organizer_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_events_organizer_id'), table_name='events')
    op.drop_table('events')
