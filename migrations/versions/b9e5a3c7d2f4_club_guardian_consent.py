"""club_members.pending_guardian and email_tokens.subject_id: a child joins a club only with a guardian's e-mailed consent (task 36.2b)

Revision ID: b9e5a3c7d2f4
Revises: a8d4f2b6c1e3
Create Date: 2026-12-03 22:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b9e5a3c7d2f4'
down_revision: str | Sequence[str] | None = 'a8d4f2b6c1e3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('club_members', sa.Column('pending_guardian', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('email_tokens', sa.Column('subject_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('email_tokens', 'subject_id')
    op.drop_column('club_members', 'pending_guardian')
