"""custom tournaments: a Swiss's tie-breaks in the organiser's order (task 47.3)

Revision ID: d5a9b3e7f2c8
Revises: c4f8a2d6e1b7
Create Date: 2026-12-12 15:00:00.000000

A custom Swiss ranks a tie by the tie-breaks its organiser chose (src/services/tiebreaks.py). A tournament announced
before this has none stored and keeps the default order (an empty value of a Swiss reads as the default).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd5a9b3e7f2c8'
down_revision: str | Sequence[str] | None = 'c4f8a2d6e1b7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('events', sa.Column('tiebreaks', sa.String(length=120), server_default='', nullable=False))


def downgrade() -> None:
    op.drop_column('events', 'tiebreaks')
