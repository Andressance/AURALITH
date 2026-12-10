"""federation outbox for retried deliveries

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-12-06

Guarded like the previous revisions: a fresh database may already have the table
through the repair migration, and it must not stop an upgrade.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "c5d6e7f8a9b0"
down_revision: Union[str, Sequence[str], None] = "b4c5d6e7f8a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "federation_outbox"


def _create_table() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instance_id", sa.String(length=64), nullable=False),
        sa.Column("resource", sa.String(length=160), nullable=False),
        sa.Column("path", sa.String(length=120), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=False),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
    )
    for name, columns in (
        ("ix_federation_outbox_instance_id", ["instance_id"]),
        ("ix_federation_outbox_resource", ["resource"]),
        ("ix_federation_outbox_next_attempt_at", ["next_attempt_at"]),
    ):
        op.create_index(name, TABLE, columns)


def upgrade() -> None:
    if TABLE not in set(inspect(op.get_bind()).get_table_names()):
        _create_table()


def downgrade() -> None:
    if TABLE in set(inspect(op.get_bind()).get_table_names()):
        op.drop_table(TABLE)
