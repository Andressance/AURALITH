"""Instance moderation and explicit remote download permissions.

Revision ID: a9b0c1d2e3f4
Revises: f8a9b0c1d2e3
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "a9b0c1d2e3f4"
down_revision: str | None = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


DOWNLOAD_COLUMNS = (
    ("remote_playlist_shares", "allow_downloads"),
    ("shared_remote_playlists", "allow_downloads"),
    ("remote_library_shares", "allow_downloads"),
    ("shared_remote_libraries", "allow_downloads"),
    ("remote_item_shares", "allow_downloads"),
    ("shared_remote_items", "allow_downloads"),
    ("remote_audio_grants", "download"),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    for table, column in DOWNLOAD_COLUMNS:
        if table not in tables:
            continue
        columns = {item["name"] for item in inspect(bind).get_columns(table)}
        if column in columns:
            continue
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column(column, sa.Boolean(), nullable=False, server_default=sa.false())
            )
            batch.alter_column(column, server_default=None)

    if "blocked_remote_instances" not in tables:
        op.create_table(
            "blocked_remote_instances",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("instance_id", sa.String(length=64), nullable=False),
            sa.Column("base_url", sa.String(length=255), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("instance_id", name="uq_blocked_remote_instance"),
        )
        op.alter_column("blocked_remote_instances", "created_at", server_default=None)


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if "blocked_remote_instances" in tables:
        op.drop_table("blocked_remote_instances")
    for table, column in reversed(DOWNLOAD_COLUMNS):
        if table not in tables:
            continue
        columns = {item["name"] for item in inspect(bind).get_columns(table)}
        if column in columns:
            with op.batch_alter_table(table) as batch:
                batch.drop_column(column)
