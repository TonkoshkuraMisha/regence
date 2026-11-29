"""decision appeals: reports.kind decision_appeal and reports.action overturn (DSA statement of reasons)

The CHECK sets of reports.kind and reports.action are rebuilt with the new values (src/models/moderation.py), as in
e9b3f6a2d4c8. No rows change.

Revision ID: d6b2f8a4c1e3
Revises: c5a9e3d7f2b1
Create Date: 2026-11-29 20:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd6b2f8a4c1e3'
down_revision: str | Sequence[str] | None = 'c5a9e3d7f2b1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = ('player', 'message', 'cheat_review', 'appeal', 'translation', 'content', 'held', 'sponsor_claim')
NEW_KINDS = (*OLD_KINDS, 'decision_appeal')
OLD_ACTIONS = ('dismiss', 'warn', 'chat_ban', 'mark_cheater', 'clear_cheater', 'accept', 'hide', 'release',
               'grant_sponsor')
NEW_ACTIONS = (*OLD_ACTIONS, 'overturn')


def _check(column: str, values: tuple[str, ...]) -> None:
    op.drop_constraint(f'ck_reports_{column}', 'reports', type_='check')
    listed = ', '.join(f"'{value}'" for value in values)
    op.create_check_constraint(f'ck_reports_{column}', 'reports', f'{column} IN ({listed})')


def upgrade() -> None:
    """Upgrade schema."""
    _check('kind', NEW_KINDS)
    _check('action', NEW_ACTIONS)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM reports WHERE kind = 'decision_appeal'")
    op.execute("UPDATE reports SET action = 'dismiss' WHERE action = 'overturn'")
    _check('kind', OLD_KINDS)
    _check('action', OLD_ACTIONS)
