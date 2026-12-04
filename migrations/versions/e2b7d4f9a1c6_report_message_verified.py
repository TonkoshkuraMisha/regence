"""reports.message_verified: whether a reported chat message matches the server's copy (task 39.14)

A report on a game chat message carried only the reporter's text. Now the server keeps a short-lived copy of the game
chat (src/services/game_chat_log.py) and marks the report: true - the reported player wrote this text, false - the server
has no such message (the moderator sees "not verified"), null - not a chat message report (texts the server itself
recorded: held texts, posts, direct messages) or a report filed before this change.

Revision ID: e2b7d4f9a1c6
Revises: d8a4c2e6f9b3
Create Date: 2026-12-04 01:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e2b7d4f9a1c6'
down_revision: str | Sequence[str] | None = 'd8a4c2e6f9b3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('reports', sa.Column('message_verified', sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column('reports', 'message_verified')
