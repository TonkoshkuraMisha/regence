"""users: two-step sign-in - the encrypted authenticator secret, when it was turned on, the last accepted step, recovery codes (task 35.13)

Revision ID: f7a3c9e1b5d2
Revises: e5c1a7d3f9b2
Create Date: 2026-12-03 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f7a3c9e1b5d2'
down_revision: str | Sequence[str] | None = 'e5c1a7d3f9b2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('totp_secret_enc', sa.String(length=255), nullable=True))
    op.add_column('users', sa.Column('totp_enabled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('totp_last_step', sa.Integer(), nullable=True))
    op.add_column('users', sa.Column('totp_recovery', sa.Text(), nullable=True))


def downgrade() -> None:
    for column in ('totp_recovery', 'totp_last_step', 'totp_enabled_at', 'totp_secret_enc'):
        op.drop_column('users', column)
