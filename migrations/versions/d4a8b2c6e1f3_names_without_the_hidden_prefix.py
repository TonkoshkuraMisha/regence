"""team and club names chosen before "#" was reserved lose it (task 39.66)

Revision ID: d4a8b2c6e1f3
Revises: c3f7a1d9e5b2
Create Date: 2026-12-10 08:00:00.000000

Cold audit 10.12: a moderator's hide renames a team or a club to "#<id>" (task 46.2), and since then a player cannot
choose a name starting with "#". A team named that way before - "#5" - would make the hide of team 5 fail on the
case-insensitive unique name (uq_teams_name_lower, task 39.57), a 500 for the moderator; and an old club "#12" would
pass for a hidden one. Such names lose the "#"; when what is left is empty or already taken, the row gets the neutral
"team <id>" / "club <id>". A name a hide produced is "#" and the row's own id, and only that is left as it is (an
old "#5" on another row looks the same but is a player's choice). Data only - the
downgrade cannot know the old names and changes nothing.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd4a8b2c6e1f3'
down_revision: str | Sequence[str] | None = 'c3f7a1d9e5b2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        UPDATE teams t SET name = CASE
            WHEN btrim(substr(t.name, 2)) = ''
              OR EXISTS (SELECT 1 FROM teams other WHERE other.id <> t.id
                         AND lower(other.name) = lower(btrim(substr(t.name, 2))))
            THEN 'team ' || t.id
            ELSE btrim(substr(t.name, 2)) END
        WHERE t.name LIKE '#%' AND t.name <> '#' || t.id
    """)
    op.execute("""
        UPDATE clubs c SET name = CASE
            WHEN btrim(substr(c.name, 2)) = '' THEN 'club ' || c.id
            ELSE btrim(substr(c.name, 2)) END
        WHERE c.name LIKE '#%' AND c.name <> '#' || c.id
    """)


def downgrade() -> None:
    pass
