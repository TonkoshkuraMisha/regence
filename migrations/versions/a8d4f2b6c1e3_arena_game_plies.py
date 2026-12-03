"""arena_games.plies: half-moves of a finished arena game, for the finished arena's summary (task 33.7)

Revision ID: a8d4f2b6c1e3
Revises: f7a3c9e1b5d2
Create Date: 2026-12-03 18:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a8d4f2b6c1e3'
down_revision: str | Sequence[str] | None = 'f7a3c9e1b5d2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('arena_games', sa.Column('plies', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('arena_games', 'plies')
