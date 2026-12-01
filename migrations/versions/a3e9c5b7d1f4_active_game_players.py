"""active_game_players: one live game per player, enforced by the database (task 35.6)

A row per player in a game between people that is in progress, user_id as the primary key: a second live game for the
same player cannot be written. Backfilled from the games now in progress (the latest game of a player if a past race
left two).

Revision ID: a3e9c5b7d1f4
Revises: f2d8b4a6c1e9
Create Date: 2026-12-01 19:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3e9c5b7d1f4'
down_revision: str | Sequence[str] | None = 'f2d8b4a6c1e9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'active_game_players',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('game_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['game_id'], ['games.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'),
    )
    op.create_index(op.f('ix_active_game_players_game_id'), 'active_game_players', ['game_id'], unique=False)
    for side in ('white', 'black'):
        op.execute(sa.text(
            f"INSERT INTO active_game_players (user_id, game_id) "
            f"SELECT DISTINCT ON (g.{side}_player_id) g.{side}_player_id, g.id FROM games g "
            f"WHERE g.status = 'IN_PROGRESS' ORDER BY g.{side}_player_id, g.id DESC "
            "ON CONFLICT (user_id) DO NOTHING"
        ))


def downgrade() -> None:
    op.drop_index(op.f('ix_active_game_players_game_id'), table_name='active_game_players')
    op.drop_table('active_game_players')
