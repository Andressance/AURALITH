"""public playlist visibility

Revision ID: b1c2d3e4f5a6
Revises: a9b0c1d2e3f4
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "b1c2d3e4f5a6"
down_revision: str | None = "a9b0c1d2e3f4"
branch_labels = None
depends_on = None


def _add_visibility(table: str) -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if table not in tables:
        return
    columns = {column["name"] for column in inspect(bind).get_columns(table)}
    if "visibility" in columns:
        return
    with op.batch_alter_table(table) as batch:
        batch.add_column(
            sa.Column(
                "visibility",
                sa.String(length=16),
                nullable=False,
                server_default="private",
            )
        )
        batch.alter_column("visibility", server_default=None)


def upgrade() -> None:
    _add_visibility("playlists")
    _add_visibility("shared_remote_playlists")


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    for table in ("shared_remote_playlists", "playlists"):
        if table not in tables:
            continue
        columns = {column["name"] for column in inspect(bind).get_columns(table)}
        if "visibility" in columns:
            with op.batch_alter_table(table) as batch:
                batch.drop_column("visibility")
