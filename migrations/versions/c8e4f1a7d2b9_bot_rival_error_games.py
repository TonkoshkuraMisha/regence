"""bot_rival_error_games: one mark a game whose rival mistakes are counted (task 39.178)

Revision ID: c8e4f1a7d2b9
Revises: b4d7e2a9c1f3
Create Date: 2026-12-25 13:30:00.000000

memory.record_rival_errors counted a game's review mistakes only when the game came after the pair's last counted one
(bot_rivals.errors_game_id), so a review that finished after a later game's was never counted (cold audit 25.12). Now each
counted game has its own row, claimed by an insert that ignores a duplicate; errors_game_id stays as the floor of the games
counted before and no longer moves. A new table only: nothing existing changes.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c8e4f1a7d2b9'
down_revision: str | Sequence[str] | None = 'b4d7e2a9c1f3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('bot_rival_error_games',
    sa.Column('game_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['game_id'], ['games.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('game_id')
    )


def downgrade() -> None:
    op.drop_table('bot_rival_error_games')
