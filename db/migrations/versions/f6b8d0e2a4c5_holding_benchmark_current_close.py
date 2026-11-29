"""holding benchmark current close

Revision ID: f6b8d0e2a4c5
Revises: e5a7c9d1f3b4
Create Date: 2026-11-26 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f6b8d0e2a4c5'
down_revision: Union[str, Sequence[str], None] = 'e5a7c9d1f3b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'mutual_fund_holdings',
        sa.Column('benchmark_current_close', sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('mutual_fund_holdings', 'benchmark_current_close')
