"""sponsor badge and sponsor claims (task 25.4)

users.sponsor_since (the badge, set by a moderator) and a new kind of moderation request sponsor_claim with the decision
grant_sponsor: the CHECK sets of reports.kind and reports.action are rebuilt with the new values (src/models/moderation.py).

Revision ID: e9b3f6a2d4c8
Revises: d2a8e5b1c9f4
Create Date: 2026-11-29 03:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e9b3f6a2d4c8'
down_revision: str | Sequence[str] | None = 'd2a8e5b1c9f4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = ('player', 'message', 'cheat_review', 'appeal', 'translation', 'content', 'held')
NEW_KINDS = (*OLD_KINDS, 'sponsor_claim')
OLD_ACTIONS = ('dismiss', 'warn', 'chat_ban', 'mark_cheater', 'clear_cheater', 'accept', 'hide', 'release')
NEW_ACTIONS = (*OLD_ACTIONS, 'grant_sponsor')


def _check(column: str, values: tuple[str, ...]) -> None:
    op.drop_constraint(f'ck_reports_{column}', 'reports', type_='check')
    listed = ', '.join(f"'{value}'" for value in values)
    op.create_check_constraint(f'ck_reports_{column}', 'reports', f'{column} IN ({listed})')


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('users', sa.Column('sponsor_since', sa.DateTime(timezone=True), nullable=True))
    _check('kind', NEW_KINDS)
    _check('action', NEW_ACTIONS)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM reports WHERE kind = 'sponsor_claim'")
    _check('action', OLD_ACTIONS)
    _check('kind', OLD_KINDS)
    op.drop_column('users', 'sponsor_since')
