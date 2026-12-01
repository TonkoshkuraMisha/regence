"""rating_history: the rating ledger (task 35.4)

One row per rating change of a player - a rated game (kind "game") or a compensation for a game lost to a cheater -
with UNIQUE(game_id, user_id, kind), so a game can never change a rating twice. The existing history is backfilled
from the games table (the ratings at the start and the deltas saved when each rated game finished); the category is
the time-control rule of src/services/rating.classify_time_control, frozen here: base + 40 x increment, bullet below
3 minutes, blitz below 8, rapid below 25, classical above.

Revision ID: f2d8b4a6c1e9
Revises: e1c7a9f3b5d2
Create Date: 2026-12-01 18:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f2d8b4a6c1e9'
down_revision: str | Sequence[str] | None = 'e1c7a9f3b5d2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CATEGORY_SQL = (
    "CASE WHEN g.base_time_ms + 40 * g.increment_ms < 180000 THEN 'bullet' "
    "WHEN g.base_time_ms + 40 * g.increment_ms < 480000 THEN 'blitz' "
    "WHEN g.base_time_ms + 40 * g.increment_ms < 1500000 THEN 'rapid' ELSE 'classical' END"
)


def upgrade() -> None:
    op.create_table(
        'rating_history',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('game_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('category', sa.String(length=16), nullable=False),
        sa.Column('rating_before', sa.Integer(), nullable=False),
        sa.Column('rating_after', sa.Integer(), nullable=False),
        sa.Column('delta', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("kind IN ('game', 'compensation')", name='ck_rating_history_kind'),
        sa.CheckConstraint("category IN ('bullet', 'blitz', 'rapid', 'classical')", name='ck_rating_history_category'),
        sa.ForeignKeyConstraint(['game_id'], ['games.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('game_id', 'user_id', 'kind', name='uq_rating_history_game_user_kind'),
    )
    op.create_index(op.f('ix_rating_history_game_id'), 'rating_history', ['game_id'], unique=False)
    op.create_index(op.f('ix_rating_history_user_id'), 'rating_history', ['user_id'], unique=False)
    for side in ('white', 'black'):
        op.execute(sa.text(
            "INSERT INTO rating_history (game_id, user_id, kind, category, rating_before, rating_after, delta, created_at) "
            f"SELECT g.id, g.{side}_player_id, 'game', {CATEGORY_SQL}, g.{side}_initial_rating, "
            f"g.{side}_initial_rating + g.{side}_rating_delta, g.{side}_rating_delta, COALESCE(g.finished_at, now()) "
            "FROM games g WHERE g.status = 'COMPLETED' AND g.is_rated "
            f"AND g.{side}_initial_rating IS NOT NULL AND g.{side}_rating_delta IS NOT NULL"
        ))


def downgrade() -> None:
    op.drop_index(op.f('ix_rating_history_user_id'), table_name='rating_history')
    op.drop_index(op.f('ix_rating_history_game_id'), table_name='rating_history')
    op.drop_table('rating_history')
