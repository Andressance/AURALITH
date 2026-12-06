"""opt-in read-only remote libraries

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-12-05

Guarded like the previous revisions: a fresh database may already have these
tables through the repair migration, and a table that exists must not stop an
upgrade that still has to create the other.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "b4c5d6e7f8a9"
down_revision: Union[str, Sequence[str], None] = "a3b4c5d6e7f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARES = "remote_library_shares"
RECEIVED = "shared_remote_libraries"


def _create_shares() -> None:
    op.create_table(
        SHARES,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("instance_id", sa.String(length=64), nullable=False),
        sa.Column("remote_key", sa.String(length=32), nullable=False),
        sa.Column("remote_username", sa.String(length=64), nullable=False),
        sa.Column("remote_display_name", sa.String(length=120), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "user_id", "instance_id", "remote_key", name="uq_remote_library_share"
        ),
    )
    for name, columns in (
        ("ix_remote_library_shares_user_id", ["user_id"]),
        ("ix_remote_library_shares_instance_id", ["instance_id"]),
        ("ix_remote_library_shares_remote_key", ["remote_key"]),
    ):
        op.create_index(name, SHARES, columns)


def _create_received() -> None:
    op.create_table(
        RECEIVED,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("instance_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=32), nullable=False),
        sa.Column("owner_username", sa.String(length=64), nullable=False),
        sa.Column("owner_display_name", sa.String(length=120), nullable=True),
        sa.Column("track_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("artist_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("album_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "user_id", "instance_id", "owner_key", name="uq_shared_remote_library"
        ),
    )
    for name, columns in (
        ("ix_shared_remote_libraries_user_id", ["user_id"]),
        ("ix_shared_remote_libraries_instance_id", ["instance_id"]),
        ("ix_shared_remote_libraries_owner_key", ["owner_key"]),
    ):
        op.create_index(name, RECEIVED, columns)


def upgrade() -> None:
    tables = set(inspect(op.get_bind()).get_table_names())
    if SHARES not in tables:
        _create_shares()
    if RECEIVED not in tables:
        _create_received()


def downgrade() -> None:
    tables = set(inspect(op.get_bind()).get_table_names())
    if RECEIVED in tables:
        op.drop_table(RECEIVED)
    if SHARES in tables:
        op.drop_table(SHARES)
