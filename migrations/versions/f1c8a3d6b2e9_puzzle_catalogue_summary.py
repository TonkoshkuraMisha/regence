"""the puzzle catalogue summary and the showcase index (task 54.2)

Before the full open puzzle database comes in (6.2 million puzzles instead of 27 thousand), the puzzle page's
catalogue reads must not grow with it. Measured on 6.1 million puzzles (27.12.2026): the count of puzzles per theme and
stage took 16 s on every API process's first request, a theme's showcase up to 1.4 s, a goal's showcase 1.6 s.

- puzzle_theme_stats: the count and the showcase ids of every theme at every stage, derived by
  src/services/puzzle_stats.refresh. It starts empty: scripts/import_puzzles.py fills an empty summary at the next
  deploy, and until then the readers compute the same values live, as before.
- ix_puzzles_showcase: the showcase order (stage, popularity desc, plays desc, id) for a goal's showcase.

Revision ID: f1c8a3d6b2e9
Revises: e4b9c2d7a1f6
Create Date: 2026-12-27 01:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f1c8a3d6b2e9'
down_revision: str | Sequence[str] | None = 'e4b9c2d7a1f6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Creates the summary table and the showcase index."""
    op.create_table(
        'puzzle_theme_stats',
        sa.Column('theme', sa.String(length=40), nullable=False),
        sa.Column('stage', sa.Integer(), nullable=False),
        sa.Column('puzzles', sa.Integer(), nullable=False),
        sa.Column('showcase', sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint('theme', 'stage'),
    )
    op.create_index(
        'ix_puzzles_showcase', 'puzzles',
        ['stage', sa.text('popularity DESC'), sa.text('plays DESC'), 'id'], unique=False,
    )


def downgrade() -> None:
    """Drops the showcase index and the summary table."""
    op.drop_index('ix_puzzles_showcase', table_name='puzzles')
    op.drop_table('puzzle_theme_stats')
