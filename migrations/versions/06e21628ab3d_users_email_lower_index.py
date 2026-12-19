"""users: index on lower(email) for password reset and the address check (task 39.98)

Revision ID: 06e21628ab3d
Revises: f1c7a4e2b8d6
Create Date: 2026-12-19 15:00:00.000000

A password reset request (answered without login) and the check whether an address belongs to another player look the
e-mail up as lower(email); the plain index on email cannot serve that expression, so each request read the whole users
table. The index is built concurrently: sign-ups and logins keep flowing meanwhile.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '06e21628ab3d'
down_revision: str | Sequence[str] | None = 'f1c7a4e2b8d6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Built CONCURRENTLY outside the migration's transaction, as c8f1a5d3e7b9 does: a build that failed half-way leaves an
    # INVALID index, so it is dropped first. The autocommit block commits the migrations run before it.
    with op.get_context().autocommit_block():
        op.drop_index('ix_users_email_lower', table_name='users', if_exists=True, postgresql_concurrently=True)
        op.create_index('ix_users_email_lower', 'users', [sa.text('lower(email)')], unique=False,
                        postgresql_concurrently=True)


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index('ix_users_email_lower', table_name='users', if_exists=True, postgresql_concurrently=True)
