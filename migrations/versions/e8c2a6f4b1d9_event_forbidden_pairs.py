"""custom tournaments: forbidden pairs of a Swiss (task 47.3c)

Revision ID: e8c2a6f4b1d9
Revises: d5a9b3e7f2c8
Create Date: 2026-12-15 07:00:00.000000

The organiser of a custom Swiss keeps a few pairs of entered players apart (owner decision of 10.12.2026, section 15.2);
adding or removing one is an action of the organiser's log, so its kinds widen by two.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e8c2a6f4b1d9'
down_revision: str | Sequence[str] | None = 'd5a9b3e7f2c8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = "kind IN ('created', 'cancelled', 'removed')"
NEW_KINDS = "kind IN ('created', 'cancelled', 'removed', 'pair_forbidden', 'pair_allowed')"


def upgrade() -> None:
    op.create_table(
        'event_forbidden_pairs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('event_id', sa.Integer(), nullable=False),
        sa.Column('first_entry', sa.Integer(), nullable=False),
        sa.Column('second_entry', sa.Integer(), nullable=False),
        sa.CheckConstraint('first_entry < second_entry', name='ck_event_forbidden_pairs_order'),
        sa.ForeignKeyConstraint(['event_id'], ['events.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['first_entry'], ['arena_players.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['second_entry'], ['arena_players.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('event_id', 'first_entry', 'second_entry', name='uq_event_forbidden_pairs_pair'),
    )
    op.create_index(op.f('ix_event_forbidden_pairs_first_entry'), 'event_forbidden_pairs', ['first_entry'], unique=False)
    op.create_index(op.f('ix_event_forbidden_pairs_second_entry'), 'event_forbidden_pairs', ['second_entry'],
                    unique=False)
    op.drop_constraint('ck_event_actions_kind', 'event_actions', type_='check')
    op.create_check_constraint('ck_event_actions_kind', 'event_actions', NEW_KINDS)


def downgrade() -> None:
    op.execute("DELETE FROM event_actions WHERE kind IN ('pair_forbidden', 'pair_allowed')")
    op.drop_constraint('ck_event_actions_kind', 'event_actions', type_='check')
    op.create_check_constraint('ck_event_actions_kind', 'event_actions', OLD_KINDS)
    op.drop_index(op.f('ix_event_forbidden_pairs_second_entry'), table_name='event_forbidden_pairs')
    op.drop_index(op.f('ix_event_forbidden_pairs_first_entry'), table_name='event_forbidden_pairs')
    op.drop_table('event_forbidden_pairs')
