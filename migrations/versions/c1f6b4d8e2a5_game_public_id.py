"""games.public_id: a random short id for new game links; old numeric links keep working (task 35.14b, decision 7.7)

Revision ID: c1f6b4d8e2a5
Revises: b9e5a3c7d2f4
Create Date: 2026-12-04 00:30:00.000000

No backfill: games from before keep NULL and their numeric links; every new game gets an id from the model.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c1f6b4d8e2a5'
down_revision: str | Sequence[str] | None = 'b9e5a3c7d2f4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('games', sa.Column('public_id', sa.String(length=12), nullable=True))
    op.create_index(op.f('ix_games_public_id'), 'games', ['public_id'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_games_public_id'), table_name='games')
    op.drop_column('games', 'public_id')
