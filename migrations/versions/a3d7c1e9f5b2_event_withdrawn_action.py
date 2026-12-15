"""custom tournaments: the log records a player withdrawn after no-shows (task 47.5e)

Revision ID: a3d7c1e9f5b2
Revises: e8c2a6f4b1d9
Create Date: 2026-12-15 08:00:00.000000

A custom tournament withdraws a player after two no-shows in a row (task 47.4b); the organiser's log now shows it, so
its kinds widen by one.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3d7c1e9f5b2'
down_revision: str | Sequence[str] | None = 'e8c2a6f4b1d9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = "kind IN ('created', 'cancelled', 'removed', 'pair_forbidden', 'pair_allowed')"
NEW_KINDS = "kind IN ('created', 'cancelled', 'removed', 'pair_forbidden', 'pair_allowed', 'withdrawn')"


def upgrade() -> None:
    op.drop_constraint('ck_event_actions_kind', 'event_actions', type_='check')
    op.create_check_constraint('ck_event_actions_kind', 'event_actions', NEW_KINDS)


def downgrade() -> None:
    op.execute("DELETE FROM event_actions WHERE kind = 'withdrawn'")
    op.drop_constraint('ck_event_actions_kind', 'event_actions', type_='check')
    op.create_check_constraint('ck_event_actions_kind', 'event_actions', OLD_KINDS)
