"""audio for granted remote libraries

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-12-06

A grant used to point at a playlist and nothing else. Library audio reuses the
same token table, so ``playlist_id`` becomes nullable and ``library_owner_key``
names the alternative resource. Guarded like the previous revisions: the repair
migration may already have created the table, and a column that exists must not
stop the rest of the upgrade.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "d6e7f8a9b0c1"
down_revision: Union[str, Sequence[str], None] = "c5d6e7f8a9b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GRANTS = "remote_audio_grants"
SHARES = "remote_library_shares"
LIBRARY_INDEX = "ix_remote_audio_grants_library_resource"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    share_columns = {column["name"] for column in inspector.get_columns(SHARES)}
    if "allow_audio" not in share_columns:
        op.add_column(
            SHARES,
            sa.Column(
                "allow_audio",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )

    grant_columns = {
        column["name"]: column for column in inspector.get_columns(GRANTS)
    }
    if "library_owner_key" not in grant_columns:
        op.add_column(
            GRANTS, sa.Column("library_owner_key", sa.String(length=32), nullable=True)
        )
    if "playlist_id" in grant_columns and not grant_columns["playlist_id"].get(
        "nullable", True
    ):
        # SQLite cannot drop NOT NULL in place; batch mode recreates the table
        # with its indexes instead of leaving a half-migrated schema.
        with op.batch_alter_table(GRANTS) as batch:
            batch.alter_column(
                "playlist_id", existing_type=sa.Integer(), nullable=True
            )

    indexes = {index["name"] for index in inspect(bind).get_indexes(GRANTS)}
    if LIBRARY_INDEX not in indexes:
        op.create_index(
            LIBRARY_INDEX, GRANTS, ["library_owner_key", "track_id"]
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    # Drop every index that mentions the column before recreating the table,
    # including the single-column one a metadata-built database may have.
    for index in inspector.get_indexes(GRANTS):
        columns = index.get("column_names") or []
        if index["name"] == LIBRARY_INDEX or "library_owner_key" in columns:
            op.drop_index(index["name"], table_name=GRANTS)

    grant_columns = {
        column["name"]: column for column in inspector.get_columns(GRANTS)
    }
    if "library_owner_key" in grant_columns:
        op.execute(
            sa.text("DELETE FROM remote_audio_grants WHERE library_owner_key IS NOT NULL")
        )
        with op.batch_alter_table(GRANTS) as batch:
            batch.drop_column("library_owner_key")
    if "playlist_id" in grant_columns and grant_columns["playlist_id"].get(
        "nullable", True
    ):
        with op.batch_alter_table(GRANTS) as batch:
            batch.alter_column(
                "playlist_id", existing_type=sa.Integer(), nullable=False
            )

    share_columns = {column["name"] for column in inspector.get_columns(SHARES)}
    if "allow_audio" in share_columns:
        with op.batch_alter_table(SHARES) as batch:
            batch.drop_column("allow_audio")
