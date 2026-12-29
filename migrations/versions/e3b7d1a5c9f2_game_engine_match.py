"""games.engine_match: the engine match of a reviewed rated game (task 58.1)

Revision ID: e3b7d1a5c9f2
Revises: a7d2c4e6f8b1
Create Date: 2026-12-29 23:30:00.000000

Per side the positions with a real choice, how many followed the engine review's first line, and the same by phase and
time band (src/services/engine_match.py). Written once per game by a conditional update, which is also the mark that the
game was evaluated. A nullable column with no default: adding it rewrites nothing, so the deploy does not lock the games
table for longer than an instant. Games finished before stay null: they are not evaluated after the fact.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e3b7d1a5c9f2'
down_revision: str | Sequence[str] | None = 'a7d2c4e6f8b1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('games', sa.Column('engine_match', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('games', 'engine_match')
