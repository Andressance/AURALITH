"""shared remote tracks and albums

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-12-06

A track or an album can be sent to one remote friend on its own, without a
playlist or a whole library. The two tables mirror the playlist ones: the
source keeps the grant, the receiver keeps a reference with metadata only, and
playback grants gain a third resource alongside playlist and library.

Guarded like the previous revisions: the repair migration may already have built
these tables from the current models, and an object that exists must not stop
the rest of the upgrade.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "e7f8a9b0c1d2"
down_revision: Union[str, Sequence[str], None] = "d6e7f8a9b0c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARES = "remote_item_shares"
RECEIVED = "shared_remote_items"
GRANTS = "remote_audio_grants"
ITEM_INDEX = "ix_remote_audio_grants_item_resource"


def _create_shares() -> None:
    op.create_table(
        SHARES,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("instance_id", sa.String(length=64), nullable=False),
        sa.Column("remote_key", sa.String(length=32), nullable=False),
        sa.Column("remote_username", sa.String(length=64), nullable=False),
        sa.Column("remote_display_name", sa.String(length=120), nullable=True),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("item_key", sa.String(length=255), nullable=False),
        sa.Column("track_id", sa.Integer(), sa.ForeignKey("tracks.id"), nullable=True),
        sa.Column("album_name", sa.String(length=500), nullable=True),
        sa.Column("album_artist", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "user_id", "instance_id", "remote_key", "item_key",
            name="uq_remote_item_share",
        ),
    )
    for name, columns in (
        ("ix_remote_item_shares_user_id", ["user_id"]),
        ("ix_remote_item_shares_instance_id", ["instance_id"]),
        ("ix_remote_item_shares_remote_key", ["remote_key"]),
        ("ix_remote_item_shares_track_id", ["track_id"]),
    ):
        op.create_index(name, SHARES, columns)


def _create_received() -> None:
    op.create_table(
        RECEIVED,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("instance_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=32), nullable=False),
        sa.Column("owner_username", sa.String(length=64), nullable=False),
        sa.Column("owner_display_name", sa.String(length=120), nullable=True),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("item_key", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("artist", sa.String(length=500), nullable=True),
        sa.Column("album", sa.String(length=500), nullable=True),
        sa.Column("track_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tracks", sa.Text(), nullable=False, server_default="[]"),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "user_id", "instance_id", "owner_key", "item_key",
            name="uq_shared_remote_item",
        ),
    )
    for name, columns in (
        ("ix_shared_remote_items_user_id", ["user_id"]),
        ("ix_shared_remote_items_instance_id", ["instance_id"]),
        ("ix_shared_remote_items_owner_key", ["owner_key"]),
    ):
        op.create_index(name, RECEIVED, columns)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    if SHARES not in tables:
        _create_shares()
    if RECEIVED not in tables:
        _create_received()
    grant_columns = {
        column["name"] for column in inspector.get_columns(GRANTS)
    }
    if "item_share_id" not in grant_columns:
        # SQLite cannot add a constraint with ALTER; batch mode recreates the
        # table once, with the foreign key and its indexes.
        with op.batch_alter_table(GRANTS) as batch:
            batch.add_column(
                sa.Column(
                    "item_share_id",
                    sa.Integer(),
                    sa.ForeignKey(
                        SHARES + ".id", name="fk_remote_audio_grants_item_share_id"
                    ),
                    nullable=True,
                )
            )
    indexes = {index["name"] for index in inspect(bind).get_indexes(GRANTS)}
    if ITEM_INDEX not in indexes:
        op.create_index(ITEM_INDEX, GRANTS, ["item_share_id", "track_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    indexes = {index["name"] for index in inspector.get_indexes(GRANTS)}
    if ITEM_INDEX in indexes:
        op.drop_index(ITEM_INDEX, table_name=GRANTS)
    grant_columns = {
        column["name"] for column in inspector.get_columns(GRANTS)
    }
    if "item_share_id" in grant_columns:
        op.execute(
            sa.text("DELETE FROM remote_audio_grants WHERE item_share_id IS NOT NULL")
        )
        with op.batch_alter_table(GRANTS) as batch:
            batch.drop_column("item_share_id")
    tables = set(inspector.get_table_names())
    if RECEIVED in tables:
        op.drop_table(RECEIVED)
    if SHARES in tables:
        op.drop_table(SHARES)
