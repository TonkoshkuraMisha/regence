"""endgame_reviews: the review schedule of the endgame trainer (task 53.2)

Revision ID: d3a9f6b2c7e1
Revises: c8e4f1a7d2b9
Create Date: 2026-12-25 20:00:00.000000

A position played in the endgame trainer comes back after a day, a week, a month and then every three months
(src/services/endgame_review_rules.py): one row per player and exercise holds its place in those intervals and the moment
it is due. A new table only: nothing existing changes.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd3a9f6b2c7e1'
down_revision: str | Sequence[str] | None = 'c8e4f1a7d2b9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('endgame_reviews',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('exercise_id', sa.String(length=64), nullable=False),
    sa.Column('interval_index', sa.Integer(), nullable=False),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'exercise_id', name='uq_endgame_reviews_user_exercise')
    )


def downgrade() -> None:
    op.drop_table('endgame_reviews')
