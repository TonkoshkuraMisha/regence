"""One arena per schedule slot; the player archive indexes on games (review 03.12.2026)

Revision ID: f4c9e7a2b5d8
Revises: e3b8d6f1a4c7
Create Date: 2026-12-03 18:00:00.000000

Concurrent list requests did create slots twice (found in a real database), so the upgrade first settles the copies:
in every slot the copy with the most players stays scheduled; an extra copy nobody joined and without games is
deleted; an extra copy with players or games keeps its data and becomes a one-off arena (schedule_key NULL).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f4c9e7a2b5d8'
down_revision: str | Sequence[str] | None = 'e3b8d6f1a4c7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEDULED = sa.text("schedule_key IS NOT NULL")

# The scheduled arenas ranked inside their slot: 1 - the copy that stays (most players, then the oldest).
_RANKED = """
    SELECT a.id, row_number() OVER (
        PARTITION BY a.schedule_key, a.starts_at
        ORDER BY (SELECT count(*) FROM arena_players p WHERE p.arena_id = a.id) DESC, a.id
    ) AS rn
    FROM arenas a WHERE a.schedule_key IS NOT NULL
"""


def upgrade() -> None:
    op.execute(f"""
        DELETE FROM arenas WHERE id IN (SELECT id FROM ({_RANKED}) ranked WHERE rn > 1)
          AND NOT EXISTS (SELECT 1 FROM arena_players p WHERE p.arena_id = arenas.id)
          AND NOT EXISTS (SELECT 1 FROM arena_games g WHERE g.arena_id = arenas.id)
    """)
    op.execute(f"UPDATE arenas SET schedule_key = NULL WHERE id IN (SELECT id FROM ({_RANKED}) ranked WHERE rn > 1)")
    op.create_index('uq_arenas_schedule_slot', 'arenas', ['schedule_key', 'starts_at'], unique=True,
                    postgresql_where=SCHEDULED, sqlite_where=SCHEDULED)
    op.create_index('ix_games_white_finished', 'games', ['white_player_id', 'finished_at'])
    op.create_index('ix_games_black_finished', 'games', ['black_player_id', 'finished_at'])


def downgrade() -> None:
    op.drop_index('ix_games_black_finished', table_name='games')
    op.drop_index('ix_games_white_finished', table_name='games')
    op.drop_index('uq_arenas_schedule_slot', table_name='arenas')
