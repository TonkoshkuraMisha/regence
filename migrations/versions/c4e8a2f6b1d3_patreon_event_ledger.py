"""patreon_events: the ledger of applied Patreon webhook deliveries, unique by body digest (task 36.12, E2)

Revision ID: c4e8a2f6b1d3
Revises: a7d3f1c9e5b2
Create Date: 2026-12-02 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4e8a2f6b1d3'
down_revision: str | Sequence[str] | None = 'a7d3f1c9e5b2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'patreon_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('body_sha256', sa.String(length=64), nullable=False),
        sa.Column('event', sa.String(length=40), nullable=False),
        sa.Column('member_id', sa.String(length=64), nullable=True),
        sa.Column('patron_status', sa.String(length=32), nullable=True),
        sa.Column('amount_cents', sa.Integer(), nullable=True),
        sa.Column('last_charge_status', sa.String(length=32), nullable=True),
        sa.Column('last_charge_date', sa.String(length=40), nullable=True),
        sa.Column('result', sa.String(length=16), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('body_sha256'),
    )
    for column in ('member_id', 'user_id', 'created_at'):
        op.create_index(op.f(f'ix_patreon_events_{column}'), 'patreon_events', [column], unique=False)


def downgrade() -> None:
    for column in ('member_id', 'user_id', 'created_at'):
        op.drop_index(op.f(f'ix_patreon_events_{column}'), table_name='patreon_events')
    op.drop_table('patreon_events')
