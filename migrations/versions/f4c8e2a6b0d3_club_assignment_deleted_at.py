"""club_assignments.deleted_at: a deleted homework still counts toward the day's cap (task 39.248)

Revision ID: f4c8e2a6b0d3
Revises: e3b7d1a5c9f2
Create Date: 2027-01-01 06:00:00.000000

A real delete took a homework out of the count of club_rules.ASSIGNMENTS_PER_DAY, so a create-delete loop notified every
student of the club without end. The coach's delete now empties the row and stamps this column; the club's next delete
purges such rows once outside the day's window (src/services/clubs.unassign). A nullable column with no default: adding it rewrites nothing.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f4c8e2a6b0d3'
down_revision: str | Sequence[str] | None = 'e3b7d1a5c9f2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('club_assignments', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM club_assignments WHERE deleted_at IS NOT NULL")
    op.drop_column('club_assignments', 'deleted_at')
