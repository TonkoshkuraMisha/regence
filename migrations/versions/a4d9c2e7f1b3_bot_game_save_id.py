"""the client's id of a bot game save: a repeated save returns the game already written (task 41.44)

Revision ID: a4d9c2e7f1b3
Revises: e7c1a4b8d2f6
Create Date: 2026-12-07 22:00:00.000000

A nullable column with a unique index (an expand step): an older release never writes it, and NULL never collides.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a4d9c2e7f1b3'
down_revision: str | Sequence[str] | None = 'e7c1a4b8d2f6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("games", sa.Column("client_save_id", sa.String(length=64), nullable=True))
    op.create_index(op.f("ix_games_client_save_id"), "games", ["client_save_id"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_games_client_save_id"), table_name="games")
    op.drop_column("games", "client_save_id")
