"""seed the critic-findings AI model setting (admins change it from the AI model page)

Revision ID: a6e8c0d2f4b5
Revises: a5d7f9b1c3e4
Create Date: 2026-12-28 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a6e8c0d2f4b5'
down_revision: Union[str, Sequence[str], None] = 'a5d7f9b1c3e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "insert into app_settings (key, value) values ('critic_model', 'gemini-helium') "
            "on conflict (key) do nothing"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("delete from app_settings where key = 'critic_model'"))
