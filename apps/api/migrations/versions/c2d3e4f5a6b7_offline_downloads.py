"""persist authorized remote audio copies

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "c2d3e4f5a6b7"
down_revision: str | None = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "playlists" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("playlists")}
        if "allow_downloads" not in columns:
            with op.batch_alter_table("playlists") as batch:
                batch.add_column(
                    sa.Column(
                        "allow_downloads",
                        sa.Boolean(),
                        nullable=False,
                        server_default=sa.false(),
                    )
                )
                batch.alter_column("allow_downloads", server_default=None)

    tables = set(inspect(bind).get_table_names())
    if "offline_downloads" not in tables:
        op.create_table(
            "offline_downloads",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("instance_id", sa.String(length=64), nullable=False),
            sa.Column("owner_key", sa.String(length=32), nullable=False),
            sa.Column("source_type", sa.String(length=16), nullable=False),
            sa.Column("source_id", sa.String(length=255), nullable=False),
            sa.Column("source_track_id", sa.Integer(), nullable=False),
            sa.Column("title", sa.String(length=500), nullable=False),
            sa.Column("artist", sa.String(length=500), nullable=True),
            sa.Column("album", sa.String(length=500), nullable=True),
            sa.Column("year", sa.Integer(), nullable=True),
            sa.Column("genre", sa.String(length=200), nullable=True),
            sa.Column("duration", sa.Integer(), nullable=True),
            sa.Column("isrc", sa.String(length=12), nullable=True),
            sa.Column("stored_path", sa.String(length=1024), nullable=False),
            sa.Column("storage_provider", sa.String(length=40), nullable=True),
            sa.Column("mime_type", sa.String(length=100), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("sha256", sa.String(length=64), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.UniqueConstraint(
                "user_id",
                "instance_id",
                "source_type",
                "source_id",
                "source_track_id",
                name="uq_offline_download_source",
            ),
        )
        op.alter_column("offline_downloads", "created_at", server_default=None)
        op.create_index(
            "ix_offline_downloads_user_id",
            "offline_downloads",
            ["user_id"],
        )
        op.create_index(
            "ix_offline_downloads_instance_id",
            "offline_downloads",
            ["instance_id"],
        )
        op.create_index(
            "ix_offline_downloads_owner_key",
            "offline_downloads",
            ["owner_key"],
        )
        op.create_index(
            "ix_offline_downloads_owner_created",
            "offline_downloads",
            ["user_id", "created_at"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if "offline_downloads" in tables:
        op.drop_table("offline_downloads")
    if "playlists" in tables:
        columns = {column["name"] for column in inspect(bind).get_columns("playlists")}
        if "allow_downloads" in columns:
            with op.batch_alter_table("playlists") as batch:
                batch.drop_column("allow_downloads")
