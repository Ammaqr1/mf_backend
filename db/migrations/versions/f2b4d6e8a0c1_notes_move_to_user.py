"""move notes / ai_notes from mutual_fund_holdings to user

Revision ID: f2b4d6e8a0c1
Revises: e1a3c5d7f9b0
Create Date: 2026-12-02 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f2b4d6e8a0c1'
down_revision: Union[str, Sequence[str], None] = 'e1a3c5d7f9b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('user', sa.Column('notes', sa.Text(), nullable=True))
    op.add_column('user', sa.Column('ai_notes', sa.Text(), nullable=True))
    # existing per-holding notes are dropped (not carried over to the user)
    op.drop_column('mutual_fund_holdings', 'ai_notes')
    op.drop_column('mutual_fund_holdings', 'notes')


def downgrade() -> None:
    op.add_column('mutual_fund_holdings', sa.Column('notes', sa.Text(), nullable=True))
    op.add_column('mutual_fund_holdings', sa.Column('ai_notes', sa.Text(), nullable=True))
    op.drop_column('user', 'ai_notes')
    op.drop_column('user', 'notes')
