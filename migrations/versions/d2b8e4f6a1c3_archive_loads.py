"""archive_loads: the ledger of champions whose own PGN file was read into the archive

Revision ID: d2b8e4f6a1c3
Revises: c4e8a2f6b1d3
Create Date: 2026-12-02 18:00:00.000000

No backfill: a champion without a row has their file read once more on the next visit of their page (or by
`python -m src.db.seed`); games already in the database are skipped, so the read only adds the missing ones.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd2b8e4f6a1c3'
down_revision: str | Sequence[str] | None = 'c4e8a2f6b1d3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'archive_loads',
        sa.Column('champion', sa.String(length=32), nullable=False),
        sa.Column('source_file', sa.String(length=120), nullable=False),
        sa.Column('games_added', sa.Integer(), nullable=False),
        sa.Column('loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('champion'),
    )


def downgrade() -> None:
    op.drop_table('archive_loads')
