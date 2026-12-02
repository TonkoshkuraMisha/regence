"""result and termination as one checked pair (task 35.3)

The reasons were free strings: "agreement" in the database while events said "draw_agreement", python-chess names from
simulations ("threefold_repetition", "fifty_moves"), a generic "draw", the placeholders "normal" and "unknown". Rows are
rewritten to the registry codes of src/models/game_outcome.py (an unknowable reason becomes NULL - an imported game's
reason is NULL too), then a CHECK allows only the (result, termination) pairs of the registry on games and
correspondence_games. The SQL is frozen here: a later change to the registry needs its own migration.

Revision ID: e1c7a9f3b5d2
Revises: d6b2f8a4c1e3
Create Date: 2026-12-01 14:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e1c7a9f3b5d2'
down_revision: str | Sequence[str] | None = 'd6b2f8a4c1e3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ('games', 'correspondence_games')
# Old spelling -> registry code.
ALIASES = {'agreement': 'draw_agreement', 'normal': 'adjudication', 'threefold_repetition': 'repetition', 'fifty_moves': '50_move_rule', 'seventyfive_moves': '75_move_rule'}
# Codes whose meaning cannot be recovered: the reason becomes unknown (NULL).
UNKNOWABLE = ('draw', 'unknown')
CHECK_SQL = "termination IS NULL OR (termination = 'checkmate' AND result IN ('1-0', '0-1')) OR (termination = 'resignation' AND result IN ('1-0', '0-1')) OR (termination = 'timeout' AND result IN ('1-0', '0-1')) OR (termination = 'abandoned' AND result IN ('1-0', '0-1')) OR (termination = 'fair_play' AND result IN ('1-0', '0-1')) OR (termination = 'timeout_vs_insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'abandoned_vs_insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'stalemate' AND result IN ('1/2-1/2')) OR (termination = 'insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'draw_agreement' AND result IN ('1/2-1/2')) OR (termination = 'repetition' AND result IN ('1/2-1/2')) OR (termination = 'fivefold_repetition' AND result IN ('1/2-1/2')) OR (termination = '50_move_rule' AND result IN ('1/2-1/2')) OR (termination = '75_move_rule' AND result IN ('1/2-1/2')) OR (termination = 'adjudication' AND result IN ('1-0', '0-1', '1/2-1/2')) OR (termination = 'aborted' AND result IN ('*'))"


def upgrade() -> None:
    for table in TABLES:
        for old, new in ALIASES.items():
            op.execute(sa.text(f"UPDATE {table} SET termination = :new WHERE termination = :old").bindparams(old=old, new=new))
        op.execute(sa.text(f"UPDATE {table} SET termination = NULL WHERE termination IN :codes")
                   .bindparams(sa.bindparam('codes', expanding=True)).bindparams(codes=list(UNKNOWABLE)))
        op.create_check_constraint(f'ck_{table}_result_termination', table, CHECK_SQL)


def downgrade() -> None:
    for table in TABLES:
        op.drop_constraint(f'ck_{table}_result_termination', table, type_='check')
        op.execute(sa.text(f"UPDATE {table} SET termination = 'agreement' WHERE termination = 'draw_agreement'"))
