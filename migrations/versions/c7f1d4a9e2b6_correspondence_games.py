"""correspondence games (task 17.2)

Correspondence challenges and games: a game without a live clock where each move is due within days. The rules are
src/services/correspondence.py; the finished copy of a game goes to games.

Revision ID: c7f1d4a9e2b6
Revises: b5e2c8f1a7d3
Create Date: 2026-11-28 22:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c7f1d4a9e2b6'
down_revision: str | Sequence[str] | None = 'b5e2c8f1a7d3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'correspondence_challenges',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('from_id', sa.Integer(), nullable=False),
        sa.Column('to_id', sa.Integer(), nullable=True),
        sa.Column('days_per_move', sa.Integer(), nullable=False),
        sa.Column('color', sa.String(length=6), server_default='random', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("color IN ('white', 'black', 'random')", name='ck_correspondence_challenges_color'),
        sa.ForeignKeyConstraint(['from_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['to_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_correspondence_challenges_from_id'), 'correspondence_challenges', ['from_id'], unique=False)
    op.create_index(op.f('ix_correspondence_challenges_to_id'), 'correspondence_challenges', ['to_id'], unique=False)
    op.create_table(
        'correspondence_games',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('white_id', sa.Integer(), nullable=False),
        sa.Column('black_id', sa.Integer(), nullable=False),
        sa.Column('days_per_move', sa.Integer(), nullable=False),
        sa.Column('moves', sa.Text(), server_default='', nullable=False),
        sa.Column('fen', sa.String(length=100), nullable=False),
        sa.Column('status', sa.String(length=10), server_default='active', nullable=False),
        sa.Column('turn_deadline', sa.DateTime(timezone=True), nullable=True),
        sa.Column('draw_offer', sa.String(length=5), nullable=True),
        sa.Column('result', sa.String(length=7), nullable=True),
        sa.Column('termination', sa.String(length=32), nullable=True),
        sa.Column('game_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('last_move_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('active', 'finished')", name='ck_correspondence_games_status'),
        sa.CheckConstraint("result IN ('1-0', '0-1', '1/2-1/2')", name='ck_correspondence_games_result'),
        sa.CheckConstraint("draw_offer IN ('white', 'black')", name='ck_correspondence_games_draw_offer'),
        sa.ForeignKeyConstraint(['white_id'], ['users.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['black_id'], ['users.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['game_id'], ['games.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    for column in ('white_id', 'black_id', 'status', 'turn_deadline', 'game_id'):
        op.create_index(op.f(f'ix_correspondence_games_{column}'), 'correspondence_games', [column], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    for column in ('white_id', 'black_id', 'status', 'turn_deadline', 'game_id'):
        op.drop_index(op.f(f'ix_correspondence_games_{column}'), table_name='correspondence_games')
    op.drop_table('correspondence_games')
    op.drop_index(op.f('ix_correspondence_challenges_to_id'), table_name='correspondence_challenges')
    op.drop_index(op.f('ix_correspondence_challenges_from_id'), table_name='correspondence_challenges')
    op.drop_table('correspondence_challenges')
