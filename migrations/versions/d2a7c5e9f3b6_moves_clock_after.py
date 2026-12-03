"""moves.clock_after_ms: the mover's remaining clock after each move, exported as [%clk] (task 35.19)

Revision ID: d2a7c5e9f3b6
Revises: c1f6b4d8e2a5
Create Date: 2026-12-03 12:00:00.000000

No backfill: older moves keep NULL and their PGN has no clock comments.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd2a7c5e9f3b6'
down_revision: str | Sequence[str] | None = 'c1f6b4d8e2a5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('moves', sa.Column('clock_after_ms', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('moves', 'clock_after_ms')
