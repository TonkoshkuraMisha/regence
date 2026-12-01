"""moderation_actions: the audit log of moderator decisions; the cheater flag only by a moderator (task 35.5)

Creates the append-only table moderation_actions (who, what, on which request and player, when, why) and copies the
decisions already recorded on the reports rows into it (without a note - the reason was not stored before).

Owner decision 7.5: the automation no longer sets users.is_cheater. Flags it set before - those whose latest flag
decision is not a moderator's mark_cheater - are removed here, and each such player gets an open cheat_review request
(unless one is open already), so a moderator still looks at them. Downgrade drops the table only: the removed flags
are not restored (the review requests stay in the queue).

Revision ID: a7d3f1c9e5b2
Revises: a3e9c5b7d1f4
Create Date: 2026-12-01 21:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a7d3f1c9e5b2'
down_revision: str | Sequence[str] | None = 'a3e9c5b7d1f4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# moderation.ACTIONS / models.moderation.REPORT_ACTIONS at the time of this migration.
ACTIONS = ("dismiss", "warn", "chat_ban", "mark_cheater", "clear_cheater", "accept", "hide", "release",
           "grant_sponsor", "overturn")
# A flagged player whose latest flag decision is not a moderator's mark_cheater was flagged by the automation.
AUTO_FLAGGED = (
    "u.is_cheater AND (SELECT r.action FROM reports r WHERE r.target_id = u.id "
    "AND r.action IN ('mark_cheater', 'clear_cheater') "
    "ORDER BY r.resolved_at DESC NULLS LAST, r.id DESC LIMIT 1) IS DISTINCT FROM 'mark_cheater'"
)


def upgrade() -> None:
    listed = ", ".join(f"'{action}'" for action in ACTIONS)
    op.create_table(
        'moderation_actions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('moderator_id', sa.Integer(), nullable=True),
        sa.Column('report_id', sa.Integer(), nullable=True),
        sa.Column('target_id', sa.Integer(), nullable=True),
        sa.Column('action', sa.String(length=16), nullable=False),
        sa.Column('note', sa.String(length=300), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(f"action IN ({listed})", name='ck_moderation_actions_action'),
        sa.ForeignKeyConstraint(['moderator_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['report_id'], ['reports.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['target_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    for column in ('moderator_id', 'report_id', 'target_id', 'created_at'):
        op.create_index(op.f(f'ix_moderation_actions_{column}'), 'moderation_actions', [column], unique=False)
    op.execute(sa.text(
        "INSERT INTO moderation_actions (moderator_id, report_id, target_id, action, created_at) "
        "SELECT moderator_id, id, target_id, action, COALESCE(resolved_at, created_at) FROM reports "
        "WHERE status = 'resolved' AND action IS NOT NULL ORDER BY COALESCE(resolved_at, created_at), id"
    ))
    op.execute(sa.text(
        "INSERT INTO reports (kind, target_id, reason, status) "
        f"SELECT 'cheat_review', u.id, 'auto', 'open' FROM users u WHERE {AUTO_FLAGGED} "
        "AND NOT EXISTS (SELECT 1 FROM reports o WHERE o.target_id = u.id AND o.kind = 'cheat_review' "
        "AND o.status = 'open')"
    ))
    op.execute(sa.text(f"UPDATE users u SET is_cheater = false WHERE {AUTO_FLAGGED}"))


def downgrade() -> None:
    for column in ('created_at', 'target_id', 'report_id', 'moderator_id'):
        op.drop_index(op.f(f'ix_moderation_actions_{column}'), table_name='moderation_actions')
    op.drop_table('moderation_actions')
