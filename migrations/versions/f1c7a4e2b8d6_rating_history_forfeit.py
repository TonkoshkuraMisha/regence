"""rating_history: a tournament forfeit is a ledger row too (task 39.89, cold audit 16.12.2026, item 5)

A forfeit in a tournament with bots (a confirmed restart of a started game, or a withdrawal with a started game) changes
the rating, but no row of games exists for it, and rating_history.game_id was NOT NULL - so the change was never written
and the rating chart did not match users.*_rating. The ledger now takes such a row with kind "forfeit": game_id becomes
nullable, tournament_game_id names the tournament game, ck_rating_history_source keeps exactly one source per row, and
a unique index refuses a second forfeit row of the same game. Expand only: the previous release never writes the new
column or kind. The foreign key and the CHECKs are added NOT VALID (a short lock, no scan) and validated in an autocommit
block once the migration's transaction committed, so the scans do not hold the ADD's ACCESS EXCLUSIVE lock (review of
17.12); the unique index is built CONCURRENTLY (rating_history is a hot table), dropping a half-built one first. The SQL
is frozen here.

Revision ID: f1c7a4e2b8d6
Revises: e8b3d6f1a9c4
Create Date: 2026-12-17 02:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f1c7a4e2b8d6'
down_revision: str | Sequence[str] | None = 'e8b3d6f1a9c4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KIND_SQL = "kind IN ('game', 'compensation', 'forfeit')"
PREVIOUS_KIND_SQL = "kind IN ('game', 'compensation')"
SOURCE_SQL = ("(kind = 'forfeit' AND game_id IS NULL AND tournament_game_id IS NOT NULL)"
              " OR (kind <> 'forfeit' AND game_id IS NOT NULL AND tournament_game_id IS NULL)")
FK_NAME = 'rating_history_tournament_game_id_fkey'
UNIQUE_NAME = 'uq_rating_history_tgame_user_kind'


def upgrade() -> None:
    op.alter_column('rating_history', 'game_id', existing_type=sa.Integer(), nullable=True)
    op.add_column('rating_history', sa.Column('tournament_game_id', sa.Integer(), nullable=True))
    op.execute(f"ALTER TABLE rating_history ADD CONSTRAINT {FK_NAME} FOREIGN KEY (tournament_game_id) "
               "REFERENCES tournament_games (id) ON DELETE RESTRICT NOT VALID")
    op.drop_constraint('ck_rating_history_kind', 'rating_history', type_='check')
    op.execute(f"ALTER TABLE rating_history ADD CONSTRAINT ck_rating_history_kind CHECK ({KIND_SQL}) NOT VALID")
    op.execute(f"ALTER TABLE rating_history ADD CONSTRAINT ck_rating_history_source CHECK ({SOURCE_SQL}) NOT VALID")
    # The autocommit block commits the steps above first (Alembic's documented behaviour); then the validations scan
    # under SHARE UPDATE EXCLUSIVE and the index is built without blocking the ledger's writes. A build that failed
    # half-way leaves an INVALID index, dropped first.
    with op.get_context().autocommit_block():
        for name in (FK_NAME, 'ck_rating_history_kind', 'ck_rating_history_source'):
            op.execute(f"ALTER TABLE rating_history VALIDATE CONSTRAINT {name}")
        op.drop_index(UNIQUE_NAME, table_name='rating_history', if_exists=True, postgresql_concurrently=True)
        op.create_index(UNIQUE_NAME, 'rating_history', ['tournament_game_id', 'user_id', 'kind'], unique=True,
                        postgresql_concurrently=True)


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(UNIQUE_NAME, table_name='rating_history', if_exists=True, postgresql_concurrently=True)
    # The forfeit rows have no game to point at under the old schema: they go (the ratings in users keep the change).
    op.execute("DELETE FROM rating_history WHERE kind = 'forfeit'")
    op.drop_constraint('ck_rating_history_source', 'rating_history', type_='check')
    op.drop_constraint('ck_rating_history_kind', 'rating_history', type_='check')
    op.create_check_constraint('ck_rating_history_kind', 'rating_history', PREVIOUS_KIND_SQL)
    op.drop_constraint(FK_NAME, 'rating_history', type_='foreignkey')
    op.drop_column('rating_history', 'tournament_game_id')
    op.alter_column('rating_history', 'game_id', existing_type=sa.Integer(), nullable=False)
