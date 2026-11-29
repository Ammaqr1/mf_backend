"""holding benchmark and 1/3/5 year closing columns

Revision ID: e5a7c9d1f3b4
Revises: d4f6b8c0e2a3
Create Date: 2026-11-26 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e5a7c9d1f3b4'
down_revision: Union[str, Sequence[str], None] = 'd4f6b8c0e2a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'mutual_fund_holdings'
FLOAT_COLS = [
    'fund_1y_close',
    'fund_3y_close',
    'fund_5y_close',
    'benchmark_1y_close',
    'benchmark_3y_close',
    'benchmark_5y_close',
]


def upgrade() -> None:
    op.add_column(TABLE, sa.Column('benchmark', sa.String(length=255), nullable=True))
    for col in FLOAT_COLS:
        op.add_column(TABLE, sa.Column(col, sa.Float(), nullable=True))


def downgrade() -> None:
    for col in reversed(FLOAT_COLS):
        op.drop_column(TABLE, col)
    op.drop_column(TABLE, 'benchmark')
