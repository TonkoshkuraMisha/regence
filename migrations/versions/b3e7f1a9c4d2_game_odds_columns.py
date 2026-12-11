"""games: the odds kind and giver of a game between people (re-audit of 12.12.2026)

Revision ID: b3e7f1a9c4d2
Revises: a8d2b4f6c1e3
Create Date: 2026-12-12 01:00:00.000000

The odds with a giver (material, time, tempo) lived only in the Redis state, which is deleted when the game ends, so a
rematch accepted after the end started without them. They are now kept in the games row too, from which a finished
game's state is restored. Nullable: a game without odds (and every older game) has none.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b3e7f1a9c4d2'
down_revision: str | Sequence[str] | None = 'a8d2b4f6c1e3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('games', sa.Column('odds_kind', sa.String(length=32), nullable=True))
    op.add_column('games', sa.Column('odds_giver', sa.String(length=5), nullable=True))


def downgrade() -> None:
    op.drop_column('games', 'odds_giver')
    op.drop_column('games', 'odds_kind')
