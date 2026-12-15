"""puzzle attempt totals: what year-old attempts leave behind when the retention deletes them (owner decision 15.12)

Revision ID: d4a7c2e9f1b3
Revises: c8f1a5d3e7b9
Create Date: 2026-12-15 19:00:00.000000

A new, empty table: the daily retention task folds puzzle attempts older than a year into it before deleting them, so
the skill map, the achievements' solved count and the solve streak keep their numbers. Nothing is backfilled - the
first run folds the old attempts itself.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4a7c2e9f1b3"
down_revision: str | Sequence[str] | None = "c8f1a5d3e7b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "puzzle_attempt_totals",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("theme", sa.String(length=40), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("solved", sa.Integer(), nullable=False),
        sa.Column("clean_tail", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "theme"),
    )


def downgrade() -> None:
    op.drop_table("puzzle_attempt_totals")
