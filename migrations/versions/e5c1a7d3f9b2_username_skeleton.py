"""users.username_skeleton: what a name looks like, to refuse look-alike names (task 35.13)

Revision ID: e5c1a7d3f9b2
Revises: d2b8e4f6a1c3
Create Date: 2026-12-02 20:00:00.000000

The column is filled for the existing rows here with the rule of src/core/name_skeleton.py as it is today (NFKC, trim,
casefold, Cyrillic look-alike letters to Latin); the model keeps it in step for new rows and renamed ones.
"""
import unicodedata
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e5c1a7d3f9b2'
down_revision: str | Sequence[str] | None = 'd2b8e4f6a1c3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A frozen copy of src/core/name_skeleton._CYRILLIC_LOOKALIKES (a migration must not change when the app does).
_FOLD = str.maketrans({
    "\u0430": "a", "\u0432": "b", "\u0435": "e", "\u0456": "i", "\u0457": "i", "\u043a": "k", "\u043c": "m",
    "\u043d": "h", "\u043e": "o", "\u0440": "p", "\u0441": "c", "\u0442": "t", "\u0443": "y", "\u0445": "x",
})
BATCH = 2000


def _skeleton(name: str) -> str:
    return unicodedata.normalize("NFKC", name).strip().casefold().translate(_FOLD)[:50]


def upgrade() -> None:
    op.add_column('users', sa.Column('username_skeleton', sa.String(length=50), nullable=True))
    op.create_index(op.f('ix_users_username_skeleton'), 'users', ['username_skeleton'], unique=False)

    users = sa.table('users', sa.column('id', sa.Integer), sa.column('username', sa.String),
                     sa.column('username_skeleton', sa.String))
    bind = op.get_bind()
    last_id = 0
    while True:
        rows = bind.execute(
            sa.select(users.c.id, users.c.username).where(users.c.id > last_id).order_by(users.c.id).limit(BATCH)
        ).all()
        if not rows:
            break
        bind.execute(
            users.update().where(users.c.id == sa.bindparam("row_id")).values(username_skeleton=sa.bindparam("skel")),
            [{"row_id": row.id, "skel": _skeleton(row.username)} for row in rows],
        )
        last_id = rows[-1].id


def downgrade() -> None:
    op.drop_index(op.f('ix_users_username_skeleton'), table_name='users')
    op.drop_column('users', 'username_skeleton')
