"""app_settings table

Revision ID: b1d3f5a7c9e2
Revises: a9c1e3b5d7f0
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'b1d3f5a7c9e2'
down_revision: Union[str, Sequence[str], None] = 'a9c1e3b5d7f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'app_settings',
        sa.Column('key', sa.String(length=100), primary_key=True),
        sa.Column('value', sa.String(length=255), nullable=False, server_default=''),
    )


def downgrade() -> None:
    op.drop_table('app_settings')
