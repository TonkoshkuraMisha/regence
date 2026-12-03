"""Unique keys per round: tournament_games (tournament, round, board, stage); arena_games one game per player per Swiss round (task 35.19)

Revision ID: e3b8d6f1a4c7
Revises: d2a7c5e9f3b6
Create Date: 2026-12-03 14:00:00.000000

Rows are not deleted: if an older double generation left duplicates, the upgrade stops on the index and they are found
with, for example,
    SELECT arena_id, round, white_id, count(*) FROM arena_games WHERE round > 0 GROUP BY 1, 2, 3 HAVING count(*) > 1;
    SELECT tournament_id, round, board, stage, count(*) FROM tournament_games GROUP BY 1, 2, 3, 4 HAVING count(*) > 1;
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e3b8d6f1a4c7'
down_revision: str | Sequence[str] | None = 'd2a7c5e9f3b6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SWISS_ROUND = sa.text("round > 0")


def upgrade() -> None:
    op.create_unique_constraint(
        'uq_tournament_games_slot', 'tournament_games', ['tournament_id', 'round', 'board', 'stage'])
    for side in ('white', 'black'):
        op.create_index(f'uq_arena_games_round_{side}', 'arena_games', ['arena_id', 'round', f'{side}_id'],
                        unique=True, postgresql_where=SWISS_ROUND, sqlite_where=SWISS_ROUND)


def downgrade() -> None:
    for side in ('white', 'black'):
        op.drop_index(f'uq_arena_games_round_{side}', table_name='arena_games')
    op.drop_constraint('uq_tournament_games_slot', 'tournament_games', type_='unique')
