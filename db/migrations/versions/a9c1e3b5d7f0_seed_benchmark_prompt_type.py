"""seed the 'benchmark' prompt type (text is written from the Prompts page)

Revision ID: a9c1e3b5d7f0
Revises: f2b4d6e8a0c1
Create Date: 2026-12-03 10:00:00.000000

"""
from datetime import datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from cuid2 import Cuid


revision: str = 'a9c1e3b5d7f0'
down_revision: Union[str, Sequence[str], None] = 'f2b4d6e8a0c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PROMPT_TYPE = 'benchmark'


def upgrade() -> None:
    conn = op.get_bind()
    if conn.execute(sa.text('select 1 from prompts where type = :t'), {'t': PROMPT_TYPE}).first():
        return
    now = datetime.now()
    conn.execute(
        sa.text(
            'insert into prompts (id, type, created_at, updated_at) '
            'values (:id, :t, :now, :now)'
        ),
        {'id': Cuid(length=24).generate(), 't': PROMPT_TYPE, 'now': now},
    )


def downgrade() -> None:
    op.execute(sa.text("delete from prompts where type = 'benchmark'"))
