"""whether others see a player's online status dot (task 44.1)

Revision ID: b8e4f2a6c9d1
Revises: a4d9c2e7f1b3
Create Date: 2026-12-08 13:00:00.000000

A NOT NULL boolean with a server default (an expand step): existing rows get true, an older release never reads it.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b8e4f2a6c9d1'
down_revision: str | Sequence[str] | None = 'a4d9c2e7f1b3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("show_presence", sa.Boolean(), server_default="true", nullable=False))


def downgrade() -> None:
    op.drop_column("users", "show_presence")
