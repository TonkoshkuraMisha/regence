"""unique keys for three "check, then write" limits (task 39.57)

Revision ID: c3f7a1d9e5b2
Revises: b8e4f2a6c9d1
Create Date: 2026-12-09 15:00:00.000000

Cold audit 09.12: one waiting correspondence challenge per addressee, one open automatic review request per player and
a case-insensitive team name were kept only by a check in the service, so two requests at once both passed. Each gets a
unique index. Rows that already break one are settled first, so the index can be built on a live database: the newer
duplicate challenge or open review request is deleted (the older one stays and says the same), and a team whose name
repeats an older one in another case gets the neutral "#<id>" a moderator's hide uses (no player can choose it).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c3f7a1d9e5b2'
down_revision: str | Sequence[str] | None = 'b8e4f2a6c9d1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OPEN_CHEAT_REVIEW_WHERE = "kind = 'cheat_review' AND status = 'open'"


def upgrade() -> None:
    op.execute("""
        DELETE FROM correspondence_challenges c USING correspondence_challenges older
        WHERE c.to_id IS NOT NULL AND older.from_id = c.from_id AND older.to_id = c.to_id AND older.id < c.id
    """)
    op.create_index("uq_correspondence_challenges_pair", "correspondence_challenges", ["from_id", "to_id"],
                    unique=True, postgresql_where=sa.text("to_id IS NOT NULL"))
    op.execute("""
        DELETE FROM reports r USING reports older
        WHERE r.kind = 'cheat_review' AND r.status = 'open' AND older.kind = 'cheat_review' AND older.status = 'open'
          AND older.target_id = r.target_id AND older.id < r.id
    """)
    op.create_index("uq_reports_open_cheat_review", "reports", ["target_id"], unique=True,
                    postgresql_where=sa.text(OPEN_CHEAT_REVIEW_WHERE))
    op.execute("""
        UPDATE teams t SET name = '#' || t.id
        WHERE EXISTS (SELECT 1 FROM teams older WHERE lower(older.name) = lower(t.name) AND older.id < t.id)
    """)
    op.drop_constraint("teams_name_key", "teams", type_="unique")
    op.create_index("uq_teams_name_lower", "teams", [sa.text("lower(name)")], unique=True)


def downgrade() -> None:
    op.drop_index("uq_teams_name_lower", table_name="teams")
    op.create_unique_constraint("teams_name_key", "teams", ["name"])
    op.drop_index("uq_reports_open_cheat_review", table_name="reports")
    op.drop_index("uq_correspondence_challenges_pair", table_name="correspondence_challenges")
