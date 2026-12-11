"""project display translations

Revision ID: 3c7d2e9a41b0
Revises: 1afc5408c520
Create Date: 2026-12-11 22:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '3c7d2e9a41b0'
down_revision: Union[str, Sequence[str], None] = '1afc5408c520'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('research_projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('display_i18n', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('research_projects', schema=None) as batch_op:
        batch_op.drop_column('display_i18n')
