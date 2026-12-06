"""mail_suppressions: addresses the provider reported as permanently undeliverable or complaining (task 41.1)

Revision ID: d8f2b6a4c1e9
Revises: c5e2a8f4d1b7
Create Date: 2026-12-06 02:00:00.000000

A new table only (an expand step): an older release never reads or writes it.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd8f2b6a4c1e9'
down_revision: str | Sequence[str] | None = 'c5e2a8f4d1b7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A snapshot of the value set at the time of the migration (afterwards it lives in src/models/mail_suppression.py).
REASONS = ("hard_bounce", "invalid_email", "blocked", "spam")


def upgrade() -> None:
    op.create_table(
        "mail_suppressions",
        sa.Column("address_sha256", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("reason IN (" + ", ".join(f"'{r}'" for r in REASONS) + ")",
                           name="ck_mail_suppressions_reason"),
        sa.PrimaryKeyConstraint("address_sha256"),
    )


def downgrade() -> None:
    op.drop_table("mail_suppressions")
