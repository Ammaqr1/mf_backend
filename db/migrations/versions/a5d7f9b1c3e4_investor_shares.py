"""investor_shares

Revision ID: a5d7f9b1c3e4
Revises: a4c6e8b0d2f1
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a5d7f9b1c3e4'
down_revision: Union[str, Sequence[str], None] = 'a4c6e8b0d2f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'investor_shares',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=False),
        sa.Column('invited_by_id', sa.String(length=32), nullable=False),
        sa.Column('shared_with_id', sa.String(length=32), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['invited_by_id'], ['credentials.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['shared_with_id'], ['credentials.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'shared_with_id'),
    )
    op.create_index('ix_investor_shares_user_id', 'investor_shares', ['user_id'])
    op.create_index('ix_investor_shares_shared_with_id', 'investor_shares', ['shared_with_id'])


def downgrade() -> None:
    op.drop_index('ix_investor_shares_shared_with_id', table_name='investor_shares')
    op.drop_index('ix_investor_shares_user_id', table_name='investor_shares')
    op.drop_table('investor_shares')
