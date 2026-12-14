"""labels and user_labels

Revision ID: a4c6e8b0d2f1
Revises: 9f977cd0529f
Create Date: 2026-12-14 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a4c6e8b0d2f1'
down_revision: Union[str, Sequence[str], None] = '9f977cd0529f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'labels',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('credential_id', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('color', sa.String(length=9), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['credential_id'], ['credentials.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('credential_id', 'name'),
    )
    op.create_index('ix_labels_credential_id', 'labels', ['credential_id'])
    op.create_table(
        'user_labels',
        sa.Column('user_id', sa.String(length=32), nullable=False),
        sa.Column('label_id', sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['label_id'], ['labels.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'label_id'),
    )
    op.create_index('ix_user_labels_label_id', 'user_labels', ['label_id'])


def downgrade() -> None:
    op.drop_index('ix_user_labels_label_id', table_name='user_labels')
    op.drop_table('user_labels')
    op.drop_index('ix_labels_credential_id', table_name='labels')
    op.drop_table('labels')
