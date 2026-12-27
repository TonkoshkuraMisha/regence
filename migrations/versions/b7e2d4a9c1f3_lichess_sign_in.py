"""sign-in with Lichess: the identities' provider check takes 'lichess' (task 55.2)

Revision ID: b7e2d4a9c1f3
Revises: f1c8a3d6b2e9
Create Date: 2026-12-27 02:00:00.000000

A player may link a Lichess account as a way in (src/services/lichess_oauth.py), so the provider set of
oauth_identities widens by one. Expand only: the downgrade first deletes the Lichess identities.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b7e2d4a9c1f3'
down_revision: str | Sequence[str] | None = 'f1c8a3d6b2e9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_PROVIDERS = "provider IN ('google')"
NEW_PROVIDERS = "provider IN ('google', 'lichess')"


def upgrade() -> None:
    op.drop_constraint('ck_oauth_identities_provider', 'oauth_identities', type_='check')
    op.create_check_constraint('ck_oauth_identities_provider', 'oauth_identities', NEW_PROVIDERS)


def downgrade() -> None:
    op.execute("DELETE FROM oauth_identities WHERE provider = 'lichess'")
    op.drop_constraint('ck_oauth_identities_provider', 'oauth_identities', type_='check')
    op.create_check_constraint('ck_oauth_identities_provider', 'oauth_identities', OLD_PROVIDERS)
