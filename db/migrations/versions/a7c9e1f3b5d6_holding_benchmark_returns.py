"""holding benchmark 1/3/5y returns

Revision ID: a7c9e1f3b5d6
Revises: f6b8d0e2a4c5
Create Date: 2026-11-27 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7c9e1f3b5d6'
down_revision: Union[str, Sequence[str], None] = 'f6b8d0e2a4c5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLS = ('benchmark_return_1y', 'benchmark_return_3y', 'benchmark_return_5y')


def upgrade() -> None:
    for c in _COLS:
        op.add_column('mutual_fund_holdings', sa.Column(c, sa.Float(), nullable=True))


def downgrade() -> None:
    for c in _COLS:
        op.drop_column('mutual_fund_holdings', c)
