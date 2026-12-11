"""custom tournaments: who may enter (task 47.2)

Revision ID: e5b9f3d7a2c4
Revises: d4a8e2c6f1b3
Create Date: 2026-12-10 23:30:00.000000

Audiences beyond "open": a club, a league team, an invitation list and an entry code (owner decision of 10.12.2026 -
entry may be limited by membership, invitation or code, never by strength). The check constraint is replaced by hand
(Alembic does not compare them).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e5b9f3d7a2c4'
down_revision: str | Sequence[str] | None = 'd4a8e2c6f1b3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint('ck_events_audience', 'events', type_='check')
    op.create_check_constraint('ck_events_audience', 'events', "audience IN ('open', 'club', 'team', 'invited', 'code')")
    op.add_column('events', sa.Column('audience_ref', sa.Integer(), nullable=True))
    op.add_column('events', sa.Column('entry_code', sa.String(length=12), nullable=True))
    op.create_table(
        'event_invites',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('event_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['event_id'], ['events.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('event_id', 'user_id', name='uq_event_invites_pair'),
    )
    op.create_index(op.f('ix_event_invites_user_id'), 'event_invites', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_event_invites_user_id'), table_name='event_invites')
    op.drop_table('event_invites')
    op.drop_column('events', 'entry_code')
    op.drop_column('events', 'audience_ref')
    # A closed tournament cannot stay as "open", and its arena without the events row would become a site arena anyone
    # joins: the arena goes, and with it (ON DELETE CASCADE) its event, players and games.
    op.execute("DELETE FROM arenas WHERE id IN (SELECT arena_id FROM events WHERE audience <> 'open')")
    op.drop_constraint('ck_events_audience', 'events', type_='check')
    op.create_check_constraint('ck_events_audience', 'events', "audience IN ('open')")
