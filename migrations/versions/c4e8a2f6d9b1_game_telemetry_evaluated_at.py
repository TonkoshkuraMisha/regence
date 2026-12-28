"""games.telemetry_evaluated_at: the anti-cheat's "evaluated" mark moves into the game row (task 39.212 d)

Revision ID: c4e8a2f6d9b1
Revises: b7e2d4a9c1f3
Create Date: 2026-12-28 04:00:00.000000

The mark that a finished game's telemetry was evaluated (no second penalty for it) lived in Redis and was given back
when the commit failed - even when the commit had in fact gone through, so any later re-evaluation would penalise twice.
It is now set by the evaluation's own commit (src/services/anticheat.evaluate_game_telemetry). A nullable column with no
default: adding it rewrites nothing, so the deploy does not lock the games table for longer than an instant. Games
evaluated before stay unmarked: nothing evaluates a finished game again (the evaluation runs once, at the game's end).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4e8a2f6d9b1'
down_revision: str | Sequence[str] | None = 'b7e2d4a9c1f3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('games', sa.Column('telemetry_evaluated_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('games', 'telemetry_evaluated_at')
