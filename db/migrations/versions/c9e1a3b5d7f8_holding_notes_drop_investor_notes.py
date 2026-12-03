"""move notes / ai_notes onto mutual_fund_holdings, drop investor_notes

Revision ID: c9e1a3b5d7f8
Revises: b8d0f2a4c6e7
Create Date: 2026-12-02 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c9e1a3b5d7f8'
down_revision: Union[str, Sequence[str], None] = 'b8d0f2a4c6e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index('ix_investor_notes_user_id', table_name='investor_notes')
    op.drop_table('investor_notes')
    op.add_column('mutual_fund_holdings', sa.Column('notes', sa.Text(), nullable=True))
    op.add_column('mutual_fund_holdings', sa.Column('ai_notes', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('mutual_fund_holdings', 'ai_notes')
    op.drop_column('mutual_fund_holdings', 'notes')
    op.create_table(
        'investor_notes',
        sa.Column('id', sa.String(length=32), primary_key=True),
        sa.Column('user_id', sa.String(length=32), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('ai_notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_investor_notes_user_id', 'investor_notes', ['user_id'], unique=True)
