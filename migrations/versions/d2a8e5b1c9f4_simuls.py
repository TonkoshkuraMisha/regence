"""simultaneous exhibitions (task 17.2)

Simuls and their entries; a simul board is a correspondence game with simul_id and no deadline, so
correspondence_games.days_per_move becomes nullable. The rules are src/services/simuls.py.

Revision ID: d2a8e5b1c9f4
Revises: c7f1d4a9e2b6
Create Date: 2026-11-29 01:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd2a8e5b1c9f4'
down_revision: str | Sequence[str] | None = 'c7f1d4a9e2b6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'simuls',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('host_id', sa.Integer(), nullable=False),
        sa.Column('host_color', sa.String(length=5), server_default='white', nullable=False),
        sa.Column('max_boards', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=10), server_default='open', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('open', 'running', 'finished')", name='ck_simuls_status'),
        sa.CheckConstraint("host_color IN ('white', 'black')", name='ck_simuls_host_color'),
        sa.ForeignKeyConstraint(['host_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_simuls_host_id'), 'simuls', ['host_id'], unique=False)
    op.create_index(op.f('ix_simuls_status'), 'simuls', ['status'], unique=False)
    op.create_table(
        'simul_entries',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('simul_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['simul_id'], ['simuls.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('simul_id', 'user_id', name='uq_simul_entry'),
    )
    op.create_index(op.f('ix_simul_entries_simul_id'), 'simul_entries', ['simul_id'], unique=False)
    op.create_index(op.f('ix_simul_entries_user_id'), 'simul_entries', ['user_id'], unique=False)
    op.add_column('correspondence_games', sa.Column('simul_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_correspondence_games_simul_id'), 'correspondence_games', ['simul_id'], unique=False)
    op.create_foreign_key('correspondence_games_simul_id_fkey', 'correspondence_games', 'simuls', ['simul_id'], ['id'],
                          ondelete='CASCADE')
    op.alter_column('correspondence_games', 'days_per_move', existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM correspondence_games WHERE simul_id IS NOT NULL")
    op.alter_column('correspondence_games', 'days_per_move', existing_type=sa.Integer(), nullable=False)
    op.drop_constraint('correspondence_games_simul_id_fkey', 'correspondence_games', type_='foreignkey')
    op.drop_index(op.f('ix_correspondence_games_simul_id'), table_name='correspondence_games')
    op.drop_column('correspondence_games', 'simul_id')
    op.drop_index(op.f('ix_simul_entries_user_id'), table_name='simul_entries')
    op.drop_index(op.f('ix_simul_entries_simul_id'), table_name='simul_entries')
    op.drop_table('simul_entries')
    op.drop_index(op.f('ix_simuls_status'), table_name='simuls')
    op.drop_index(op.f('ix_simuls_host_id'), table_name='simuls')
    op.drop_table('simuls')
