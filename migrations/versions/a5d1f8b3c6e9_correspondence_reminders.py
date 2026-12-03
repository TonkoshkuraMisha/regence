"""correspondence_games.reminded_deadline: one deadline reminder per move (task 35.19)

Revision ID: a5d1f8b3c6e9
Revises: f4c9e7a2b5d8
Create Date: 2026-12-03 20:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a5d1f8b3c6e9'
down_revision: str | Sequence[str] | None = 'f4c9e7a2b5d8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('correspondence_games', sa.Column('reminded_deadline', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('correspondence_games', 'reminded_deadline')
