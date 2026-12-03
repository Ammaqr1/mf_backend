"""prompts table

Revision ID: d0f2b4c6e8a9
Revises: c9e1a3b5d7f8
Create Date: 2026-12-02 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd0f2b4c6e8a9'
down_revision: Union[str, Sequence[str], None] = 'c9e1a3b5d7f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'prompts',
        sa.Column('id', sa.String(length=32), primary_key=True),
        sa.Column('type', sa.String(length=100), nullable=False),
        sa.Column('prompt', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_prompts_type', 'prompts', ['type'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_prompts_type', table_name='prompts')
    op.drop_table('prompts')
