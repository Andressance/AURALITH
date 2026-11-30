"""track storage provider

Revision ID: d3e4f5a6b7c8
Revises: b7c8d9e0f1a2
Create Date: 2026-11-30 10:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'd3e4f5a6b7c8'
down_revision: Union[str, Sequence[str], None] = 'b7c8d9e0f1a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Records which quota holds each song when the library is split between
    # storage backends. Nullable: existing rows stay readable through fallback.
    with op.batch_alter_table('tracks') as batch_op:
        batch_op.add_column(sa.Column('storage_provider', sa.String(length=40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('tracks') as batch_op:
        batch_op.drop_column('storage_provider')
