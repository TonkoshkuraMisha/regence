"""club pages: clubs.listed - a club in the public catalogue (task 26.2)

Revision ID: a3e7c2b9d5f1
Revises: f4c1a8d3b6e9
Create Date: 2026-11-29 15:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3e7c2b9d5f1'
down_revision: str | Sequence[str] | None = 'f4c1a8d3b6e9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('clubs', sa.Column('listed', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_index(op.f('ix_clubs_listed'), 'clubs', ['listed'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_clubs_listed'), table_name='clubs')
    op.drop_column('clubs', 'listed')
