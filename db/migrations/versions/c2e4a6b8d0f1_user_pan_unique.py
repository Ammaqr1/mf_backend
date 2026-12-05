"""user.pan unique

Revision ID: c2e4a6b8d0f1
Revises: b1d3f5a7c9e2
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'c2e4a6b8d0f1'
down_revision: Union[str, Sequence[str], None] = 'b1d3f5a7c9e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Fails if two rows already share a PAN: merge/remove those first, e.g.
    #   SELECT pan, count(*) FROM "user" WHERE pan IS NOT NULL GROUP BY pan HAVING count(*) > 1;
    op.drop_constraint('uq_user_credential_pan', 'user', type_='unique')
    op.drop_index('ix_user_pan', table_name='user')
    op.create_index('ix_user_pan', 'user', ['pan'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_user_pan', table_name='user')
    op.create_index('ix_user_pan', 'user', ['pan'], unique=False)
    op.create_unique_constraint('uq_user_credential_pan', 'user', ['credentials_id', 'pan'])
