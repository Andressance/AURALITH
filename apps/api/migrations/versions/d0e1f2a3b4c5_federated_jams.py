"""support jams shared with a remote friend

Revision ID: d0e1f2a3b4c5
Revises: c2d3e4f5a6b7
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "d0e1f2a3b4c5"
down_revision: str | None = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "jams" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("jams")}
        if "federated_playlist_id" not in columns:
            with op.batch_alter_table("jams") as batch:
                batch.add_column(
                    sa.Column(
                        "federated_playlist_id",
                        sa.Integer(),
                        sa.ForeignKey("playlists.id"),
                        nullable=True,
                    )
                )
    if "jam_queue_items" in inspector.get_table_names():
        columns = {
            column["name"] for column in inspector.get_columns("jam_queue_items")
        }
        missing = {
            "added_by_remote_key": sa.Column(
                "added_by_remote_key", sa.String(length=32), nullable=True
            ),
            "added_by_instance_id": sa.Column(
                "added_by_instance_id", sa.String(length=64), nullable=True
            ),
        }
        to_add = [column for name, column in missing.items() if name not in columns]
        if to_add:
            with op.batch_alter_table("jam_queue_items") as batch:
                for column in to_add:
                    batch.add_column(column)

    tables = set(inspect(bind).get_table_names())
    if "jam_remote_participants" not in tables:
        op.create_table(
            "jam_remote_participants",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("jam_id", sa.Integer(), sa.ForeignKey("jams.id"), nullable=False),
            sa.Column("instance_id", sa.String(length=64), nullable=False),
            sa.Column("remote_key", sa.String(length=32), nullable=False),
            sa.Column("username", sa.String(length=64), nullable=False),
            sa.Column("display_name", sa.String(length=120), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint(
                "jam_id",
                "instance_id",
                "remote_key",
                name="uq_jam_remote_participant",
            ),
        )
        op.alter_column("jam_remote_participants", "created_at", server_default=None)
        op.create_index(
            "ix_jam_remote_participants_jam_id", "jam_remote_participants", ["jam_id"]
        )
        op.create_index(
            "ix_jam_remote_participants_instance_id",
            "jam_remote_participants",
            ["instance_id"],
        )
        op.create_index(
            "ix_jam_remote_participants_remote_key",
            "jam_remote_participants",
            ["remote_key"],
        )

    if "remote_jams" not in tables:
        op.create_table(
            "remote_jams",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("instance_id", sa.String(length=64), nullable=False),
            sa.Column("owner_key", sa.String(length=32), nullable=False),
            sa.Column("remote_code", sa.String(length=12), nullable=False),
            sa.Column("remote_playlist_id", sa.Integer(), nullable=False),
            sa.Column(
                "playlist_row_id",
                sa.Integer(),
                sa.ForeignKey("shared_remote_playlists.id"),
                nullable=False,
            ),
            sa.Column("host_username", sa.String(length=64), nullable=False),
            sa.Column("host_display_name", sa.String(length=120), nullable=True),
            sa.Column("joined", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="invited"),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint(
                "user_id",
                "instance_id",
                "remote_code",
                name="uq_remote_jam_user_room",
            ),
        )
        op.alter_column("remote_jams", "joined", server_default=None)
        op.alter_column("remote_jams", "status", server_default=None)
        op.alter_column("remote_jams", "created_at", server_default=None)
        op.create_index("ix_remote_jams_user_id", "remote_jams", ["user_id"])
        op.create_index("ix_remote_jams_instance_id", "remote_jams", ["instance_id"])
        op.create_index("ix_remote_jams_owner_key", "remote_jams", ["owner_key"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if "remote_jams" in tables:
        op.drop_table("remote_jams")
    if "jam_remote_participants" in tables:
        op.drop_table("jam_remote_participants")
    if "jams" in tables:
        columns = {column["name"] for column in inspect(bind).get_columns("jams")}
        if "federated_playlist_id" in columns:
            with op.batch_alter_table("jams") as batch:
                batch.drop_column("federated_playlist_id")
    if "jam_queue_items" in tables:
        columns = {
            column["name"] for column in inspect(bind).get_columns("jam_queue_items")
        }
        with op.batch_alter_table("jam_queue_items") as batch:
            for name in ("added_by_remote_key", "added_by_instance_id"):
                if name in columns:
                    batch.drop_column(name)
