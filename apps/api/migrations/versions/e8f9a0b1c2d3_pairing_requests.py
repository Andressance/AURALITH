"""pairing requests awaiting the owner's approval

Revision ID: e8f9a0b1c2d3
Revises: d7e8f9a0b1c2
Create Date: 2026-12-04

Guarded like the previous revision: the repair migration creates this table on a
brand-new database before this revision runs.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "e8f9a0b1c2d3"
down_revision: Union[str, Sequence[str], None] = "d7e8f9a0b1c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "pairing_requests"


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE in set(inspect(bind).get_table_names()):
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instance_id", sa.String(length=64), nullable=False),
        sa.Column("base_url", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=True),
        sa.Column("secret", sa.String(length=128), nullable=False),
        sa.Column("source_address", sa.String(length=45), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("instance_id", name="uq_pairing_request"),
    )
    op.create_index(
        "ix_pairing_requests_instance_id", TABLE, ["instance_id"]
    )
    op.create_index(
        "ix_pairing_requests_source_address", TABLE, ["source_address"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE in set(inspect(bind).get_table_names()):
        op.drop_table(TABLE)
