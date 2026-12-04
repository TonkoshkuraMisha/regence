"""users.coach_verified_at: the owner checked this coach, so children may join their clubs (task 41.11)

Owner decision P4 (03.12.2026): any player may create a club, but a child in kid mode joins only the club of a coach the
owner has checked (scripts/verify_coach.py sets the moment, --revoke clears it). Existing coaches start unchecked.

Revision ID: f3c8a1d2b4e7
Revises: e2b7d4f9a1c6
Create Date: 2026-12-04 02:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f3c8a1d2b4e7'
down_revision: str | Sequence[str] | None = 'e2b7d4f9a1c6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('coach_verified_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'coach_verified_at')
