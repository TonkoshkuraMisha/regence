"""correspondence_vacations: booked vacations of correspondence players, 14 days a year (task 35.19)

Revision ID: b6e2a9c4d7f1
Revises: a5d1f8b3c6e9
Create Date: 2026-12-03 22:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b6e2a9c4d7f1'
down_revision: str | Sequence[str] | None = 'a5d1f8b3c6e9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'correspondence_vacations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('days', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('days > 0', name='ck_correspondence_vacations_days'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_correspondence_vacations_user_id'), 'correspondence_vacations', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_correspondence_vacations_user_id'), table_name='correspondence_vacations')
    op.drop_table('correspondence_vacations')
