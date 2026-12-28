"""puzzle_themes.rating NOT NULL (task 54.2)

Revision ID: a7d2c4e6f8b1
Revises: d5f1b3a7c9e2
Create Date: 2026-12-28 15:00:00.000000

The copy of the puzzle's rating in puzzle_themes (d5f1b3a7c9e2) is written by every writer since 0.19.92 (the import
and re-tagging, src/services/puzzle_import.py), and the deploy's backfill filled the 9 201 709 older rows on 28.12.2026
(0 NULL on production before this migration). NOT NULL makes that a rule of the database, so the backfill and the picks'
care for unfilled rows go.

On 9.2 million rows a plain SET NOT NULL scans the table under ACCESS EXCLUSIVE - every puzzle pick waits for the scan.
So the steps of STEPS, each in its own transaction (the autocommit block; the connection's lock_timeout of env.py bounds
every lock wait, and a refused step fails the migrate run before the API handover - the old API keeps serving, and the
run is repeated):
1. fill any row still without a rating from its puzzle (none on production) - row locks only; on a database that never
   ran the removed backfill (a dev or staging copy of 0.19.91 or older) this is one UPDATE over every theme row in one
   transaction, so such a host takes it while no import or re-tagging runs;
2. a CHECK (rating IS NOT NULL) NOT VALID - a short ACCESS EXCLUSIVE, no scan; dropped first if an interrupted run left
   it;
3. VALIDATE it - the scan, under SHARE UPDATE EXCLUSIVE, which lets picks, imports and re-tagging go on (a full scan of
   the 9.2 million rows took 0.42 s on production, 28.12.2026);
4. SET NOT NULL - PostgreSQL 12+ proves it from the valid CHECK without a scan (the server runs 16);
5. drop the CHECK, now redundant.
A row written without a rating between steps 1 and 2 (no release since 0.19.92 writes one) fails step 3 loudly, and the
repeated run fills it at step 1. Every step is safe to repeat.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a7d2c4e6f8b1'
down_revision: str | Sequence[str] | None = 'd5f1b3a7c9e2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# NOT NULL ships in the same release only when the previous release runs on the new schema unchanged
# (tests/test_migrations_expand_only.py; docs/ARCHITECTURE.md, "Expand, then contract").
CONTRACT: str = (
    "The previous releases (0.19.95, 0.19.94, 0.19.92) write puzzle_themes.rating with every theme row - "
    "the import and the re-tagging set it from the puzzle (src/services/puzzle_import.py) - and no code path of them "
    "inserts a theme row without it, so a rollback runs on the NOT NULL column unchanged. The release before 0.19.92 "
    "did not know the column; it is two releases back and was replaced on production on 28.12.2026."
)

CHECK = "ck_puzzle_themes_rating_not_null"
# The SQL is frozen here (the steps of the module docstring); tests/integration/test_puzzle_theme_rating_not_null_pg.py
# runs it on PostgreSQL.
STEPS: tuple[str, ...] = (
    "UPDATE puzzle_themes AS t SET rating = p.rating FROM puzzles AS p WHERE p.id = t.puzzle_id AND t.rating IS NULL",
    f"ALTER TABLE puzzle_themes DROP CONSTRAINT IF EXISTS {CHECK}",
    f"ALTER TABLE puzzle_themes ADD CONSTRAINT {CHECK} CHECK (rating IS NOT NULL) NOT VALID",
    f"ALTER TABLE puzzle_themes VALIDATE CONSTRAINT {CHECK}",
    "ALTER TABLE puzzle_themes ALTER COLUMN rating SET NOT NULL",
    f"ALTER TABLE puzzle_themes DROP CONSTRAINT IF EXISTS {CHECK}",
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for step in STEPS:
            op.execute(step)


def downgrade() -> None:
    op.execute("ALTER TABLE puzzle_themes ALTER COLUMN rating DROP NOT NULL")
