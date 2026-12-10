"""remote friends between paired instances

Revision ID: d7e8f9a0b1c2
Revises: c3d4e5f6a7b8
Create Date: 2026-12-04

The repair migration compares the models with the live schema, so a brand-new
database already gets this column and this table before this revision runs. Every
step is guarded, which also keeps an older database (already past the repair) on
the same path.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "d7e8f9a0b1c2"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "remote_friendships"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    columns = {column["name"] for column in inspector.get_columns("users")}
    if "federation_key" not in columns:
        op.add_column(
            "users", sa.Column("federation_key", sa.String(length=32), nullable=True)
        )

    indexes = {index["name"] for index in inspect(bind).get_indexes("users")}
    if "ix_users_federation_key" not in indexes:
        op.create_index(
            "ix_users_federation_key", "users", ["federation_key"], unique=True
        )

    if TABLE not in set(inspect(bind).get_table_names()):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False
            ),
            sa.Column("instance_id", sa.String(length=64), nullable=False),
            sa.Column("remote_key", sa.String(length=32), nullable=False),
            sa.Column("remote_username", sa.String(length=64), nullable=False),
            sa.Column("remote_display_name", sa.String(length=120), nullable=True),
            sa.Column(
                "status",
                sa.String(length=16),
                nullable=False,
                server_default="pending_out",
            ),
            sa.Column(
                "created_at",
                sa.DateTime(),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column("responded_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint(
                "user_id", "instance_id", "remote_key", name="uq_remote_friendship"
            ),
        )

    indexes = {index["name"] for index in inspect(bind).get_indexes(TABLE)}
    for name, columns in (
        ("ix_remote_friendships_user_id", ["user_id"]),
        ("ix_remote_friendships_instance_id", ["instance_id"]),
        ("ix_remote_friendships_remote_key", ["remote_key"]),
    ):
        if name not in indexes:
            op.create_index(name, TABLE, columns)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE in set(inspector.get_table_names()):
        op.drop_table(TABLE)
    with op.batch_alter_table("users") as batch:
        indexes = {index["name"] for index in inspect(bind).get_indexes("users")}
        if "ix_users_federation_key" in indexes:
            batch.drop_index("ix_users_federation_key")
        columns = {column["name"] for column in inspect(bind).get_columns("users")}
        if "federation_key" in columns:
            batch.drop_column("federation_key")
