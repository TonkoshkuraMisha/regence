"""custom tournaments: the organiser's log (task 47.5)

Revision ID: c4f8a2d6e1b7
Revises: b3e7f1a9c4d2
Create Date: 2026-12-12 12:00:00.000000

Every action of a tournament's organiser - announcing, cancelling, removing a player with a reason - is recorded and
shown to the players (owner decision of 10.12.2026, section 15.7). A removed player cannot enter the tournament again.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4f8a2d6e1b7'
down_revision: str | Sequence[str] | None = 'b3e7f1a9c4d2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'event_actions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('event_id', sa.Integer(), nullable=False),
        sa.Column('actor_id', sa.Integer(), nullable=True),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('target_id', sa.Integer(), nullable=True),
        sa.Column('reason', sa.String(length=16), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("kind IN ('created', 'cancelled', 'removed')", name='ck_event_actions_kind'),
        sa.CheckConstraint("reason IN ('no_show', 'conduct', 'request', 'other')", name='ck_event_actions_reason'),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['event_id'], ['events.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['target_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_event_actions_actor_id'), 'event_actions', ['actor_id'], unique=False)
    op.create_index(op.f('ix_event_actions_event_id'), 'event_actions', ['event_id'], unique=False)
    op.create_index(op.f('ix_event_actions_target_id'), 'event_actions', ['target_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_event_actions_target_id'), table_name='event_actions')
    op.drop_index(op.f('ix_event_actions_event_id'), table_name='event_actions')
    op.drop_index(op.f('ix_event_actions_actor_id'), table_name='event_actions')
    op.drop_table('event_actions')
