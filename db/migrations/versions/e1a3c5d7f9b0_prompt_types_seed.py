"""prompt.prompt nullable; seed one row per prompt type

Revision ID: e1a3c5d7f9b0
Revises: d0f2b4c6e8a9
Create Date: 2026-12-02 15:00:00.000000

"""
from datetime import datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from cuid2 import Cuid


revision: str = 'e1a3c5d7f9b0'
down_revision: Union[str, Sequence[str], None] = 'd0f2b4c6e8a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# prompt types; to add one, add a migration inserting another row
PROMPT_TYPES = ['investor_summary']


def upgrade() -> None:
    op.alter_column('prompts', 'prompt', existing_type=sa.Text(), nullable=True)
    cuid = Cuid(length=24)
    prompts = sa.table(
        'prompts',
        sa.column('id', sa.String),
        sa.column('type', sa.String),
        sa.column('created_at', sa.DateTime),
        sa.column('updated_at', sa.DateTime),
    )
    now = datetime.now()
    conn = op.get_bind()
    for t in PROMPT_TYPES:
        exists = conn.execute(sa.text('select 1 from prompts where type = :t'), {'t': t}).first()
        if not exists:
            conn.execute(
                prompts.insert().values(id=cuid.generate(), type=t, created_at=now, updated_at=now)
            )


def downgrade() -> None:
    op.execute("update prompts set prompt = '' where prompt is null")
    op.alter_column('prompts', 'prompt', existing_type=sa.Text(), nullable=False)
