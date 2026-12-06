"""benchmark_history table

Revision ID: d3f5b7c9e1a2
Revises: c2e4a6b8d0f1
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd3f5b7c9e1a2'
down_revision: Union[str, Sequence[str], None] = 'c2e4a6b8d0f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'benchmark_history',
        sa.Column('date', sa.Date(), primary_key=True, nullable=False),
        sa.Column('benchmark_data', sa.Text(), nullable=True),
        sa.Column('is_holiday', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table('benchmark_history')
