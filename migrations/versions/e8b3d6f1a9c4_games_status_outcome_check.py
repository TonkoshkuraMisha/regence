"""games: the status agrees with the outcome, and turn is "w" or "b" (task 42.17)

Two CHECK constraints on games (src/models/game.py, STATUS_OUTCOME_SQL and TURNS): a COMPLETED game has a result and was
not ended as "aborted"; an ABORTED game has no result or "*" and no reason but "aborted"; turn is "w" or "b". Every
production row already satisfied both on 17.12.2026 (19 202 COMPLETED with a result, 15 ABORTED with "*" and "aborted",
turn only w/b), so nothing is backfilled. Each constraint is added NOT VALID and validated after: the validation takes
a lock that does not stop moves and finishes being written. The SQL is frozen here.

Revision ID: e8b3d6f1a9c4
Revises: d4a7c2e9f1b3
Create Date: 2026-12-17 01:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e8b3d6f1a9c4'
down_revision: str | Sequence[str] | None = 'd4a7c2e9f1b3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINTS = {
    'ck_games_status_outcome': (
        "(status <> 'COMPLETED' OR (result IS NOT NULL AND (termination IS NULL OR termination <> 'aborted')))"
        " AND (status <> 'ABORTED' OR ((result IS NULL OR result = '*') AND (termination IS NULL OR termination = 'aborted')))"
    ),
    'ck_games_turn': "turn IN ('w', 'b')",
}


def upgrade() -> None:
    for name, sql in CONSTRAINTS.items():
        op.execute(f"ALTER TABLE games ADD CONSTRAINT {name} CHECK ({sql}) NOT VALID")
        op.execute(f"ALTER TABLE games VALIDATE CONSTRAINT {name}")


def downgrade() -> None:
    for name in CONSTRAINTS:
        op.drop_constraint(name, 'games', type_='check')
