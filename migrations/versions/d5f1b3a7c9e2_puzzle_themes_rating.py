"""puzzle_themes: a copy of the puzzle's rating and the pick index (task 54.2 b)

Revision ID: d5f1b3a7c9e2
Revises: c4e8a2f6d9b1
Create Date: 2026-12-28 05:00:00.000000

A pick by theme and rating window probed the theme on every puzzle of the rating band: 155 ms warm, 795 ms cold for a
frequent theme in a dense band on 4.05 million puzzles. The rating copied into puzzle_themes lets one index,
(theme, rating, puzzle_id), answer it. The column is added without a default (a catalogue change, no rewrite) and the
index is built CONCURRENTLY (reads and writes go on); the existing rows are filled after the deploy by the puzzles job
in batches (src/services/puzzle_import.backfill_theme_ratings, removed once a7d2c4e6f8b1 made the column NOT NULL), so
no deploy waits for 9 million updates.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd5f1b3a7c9e2'
down_revision: str | Sequence[str] | None = 'c4e8a2f6d9b1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The autocommit block below commits this column before the build, and alembic stamps the revision only after
    # upgrade() returns: a build that fails (CONCURRENTLY waits for older snapshots under the migration's lock_timeout)
    # leaves the column without the stamp, so the next attempt of the migrate loop must not fail on it.
    op.add_column('puzzle_themes', sa.Column('rating', sa.Integer(), nullable=True), if_not_exists=True)
    # As 06e21628ab3d: outside the migration's transaction, an INVALID index of a failed build dropped first.
    with op.get_context().autocommit_block():
        op.drop_index('ix_puzzle_themes_pick', table_name='puzzle_themes', if_exists=True, postgresql_concurrently=True)
        op.create_index('ix_puzzle_themes_pick', 'puzzle_themes', ['theme', 'rating', 'puzzle_id'], unique=False,
                        postgresql_concurrently=True)


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index('ix_puzzle_themes_pick', table_name='puzzle_themes', if_exists=True, postgresql_concurrently=True)
    op.drop_column('puzzle_themes', 'rating')
