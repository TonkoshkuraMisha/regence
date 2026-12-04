"""a draw claimed when the opponent left: termination abandoned_draw (task 41.4)

The remaining player may claim a draw instead of a win when the opponent has been gone for claim_after_ms
(src/services/game_state.py, abandon_claim). The new reason joins the registry of src/models/game_outcome.py, so the
CHECK of (result, termination) on games and correspondence_games is recreated with it. The SQL is frozen here.

Revision ID: a7c3e9d1f5b2
Revises: f3c8a1d2b4e7
Create Date: 2026-12-04 02:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a7c3e9d1f5b2'
down_revision: str | Sequence[str] | None = 'f3c8a1d2b4e7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ('games', 'correspondence_games')
CHECK_SQL = "termination IS NULL OR (termination = 'checkmate' AND result IN ('1-0', '0-1')) OR (termination = 'resignation' AND result IN ('1-0', '0-1')) OR (termination = 'timeout' AND result IN ('1-0', '0-1')) OR (termination = 'abandoned' AND result IN ('1-0', '0-1')) OR (termination = 'fair_play' AND result IN ('1-0', '0-1')) OR (termination = 'timeout_vs_insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'abandoned_vs_insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'abandoned_draw' AND result IN ('1/2-1/2')) OR (termination = 'stalemate' AND result IN ('1/2-1/2')) OR (termination = 'insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'draw_agreement' AND result IN ('1/2-1/2')) OR (termination = 'repetition' AND result IN ('1/2-1/2')) OR (termination = 'fivefold_repetition' AND result IN ('1/2-1/2')) OR (termination = '50_move_rule' AND result IN ('1/2-1/2')) OR (termination = '75_move_rule' AND result IN ('1/2-1/2')) OR (termination = 'adjudication' AND result IN ('1-0', '0-1', '1/2-1/2')) OR (termination = 'aborted' AND result IN ('*'))"
PREVIOUS_CHECK_SQL = "termination IS NULL OR (termination = 'checkmate' AND result IN ('1-0', '0-1')) OR (termination = 'resignation' AND result IN ('1-0', '0-1')) OR (termination = 'timeout' AND result IN ('1-0', '0-1')) OR (termination = 'abandoned' AND result IN ('1-0', '0-1')) OR (termination = 'fair_play' AND result IN ('1-0', '0-1')) OR (termination = 'timeout_vs_insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'abandoned_vs_insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'stalemate' AND result IN ('1/2-1/2')) OR (termination = 'insufficient_material' AND result IN ('1/2-1/2')) OR (termination = 'draw_agreement' AND result IN ('1/2-1/2')) OR (termination = 'repetition' AND result IN ('1/2-1/2')) OR (termination = 'fivefold_repetition' AND result IN ('1/2-1/2')) OR (termination = '50_move_rule' AND result IN ('1/2-1/2')) OR (termination = '75_move_rule' AND result IN ('1/2-1/2')) OR (termination = 'adjudication' AND result IN ('1-0', '0-1', '1/2-1/2')) OR (termination = 'aborted' AND result IN ('*'))"


def upgrade() -> None:
    for table in TABLES:
        op.drop_constraint(f'ck_{table}_result_termination', table, type_='check')
        op.create_check_constraint(f'ck_{table}_result_termination', table, CHECK_SQL)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"UPDATE {table} SET termination = 'adjudication' WHERE termination = 'abandoned_draw'")
        op.drop_constraint(f'ck_{table}_result_termination', table, type_='check')
        op.create_check_constraint(f'ck_{table}_result_termination', table, PREVIOUS_CHECK_SQL)
