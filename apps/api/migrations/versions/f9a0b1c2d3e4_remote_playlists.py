"""read-only remote playlists

Revision ID: f9a0b1c2d3e4
Revises: e8f9a0b1c2d3
Create Date: 2026-12-04

Guarded: the repair migration creates these tables on a fresh database first.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "f9a0b1c2d3e4"
down_revision: Union[str, Sequence[str], None] = "e8f9a0b1c2d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARES = "remote_playlist_shares"
RECEIVED = "shared_remote_playlists"


def _create_shares() -> None:
    op.create_table(
        SHARES,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "playlist_id",
            sa.Integer(),
            sa.ForeignKey("playlists.id"),
            nullable=False,
        ),
        sa.Column("instance_id", sa.String(length=64), nullable=False),
        sa.Column("remote_key", sa.String(length=32), nullable=False),
        sa.Column("remote_username", sa.String(length=64), nullable=False),
        sa.Column("remote_display_name", sa.String(length=120), nullable=True),
        sa.Column(
            "role", sa.String(length=16), nullable=False, server_default="viewer"
        ),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "playlist_id",
            "instance_id",
            "remote_key",
            name="uq_remote_playlist_share",
        ),
    )
    for name, columns in (
        ("ix_remote_playlist_shares_playlist_id", ["playlist_id"]),
        ("ix_remote_playlist_shares_instance_id", ["instance_id"]),
        ("ix_remote_playlist_shares_remote_key", ["remote_key"]),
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
        sa.Column("remote_playlist_id", sa.Integer(), nullable=False),
        sa.Column("share_id", sa.Integer(), nullable=True),
        sa.Column("owner_key", sa.String(length=32), nullable=False),
        sa.Column("owner_username", sa.String(length=64), nullable=False),
        sa.Column("owner_display_name", sa.String(length=120), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "track_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("tracks", sa.Text(), nullable=False, server_default="[]"),
        sa.Column(
            "role", sa.String(length=16), nullable=False, server_default="viewer"
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "user_id",
            "instance_id",
            "remote_playlist_id",
            name="uq_shared_remote_playlist",
        ),
    )
    for name, columns in (
        ("ix_shared_remote_playlists_user_id", ["user_id"]),
        ("ix_shared_remote_playlists_instance_id", ["instance_id"]),
    ):
        op.create_index(name, RECEIVED, columns)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if SHARES not in tables:
        _create_shares()
    if RECEIVED not in tables:
        _create_received()


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if RECEIVED in tables:
        op.drop_table(RECEIVED)
    if SHARES in tables:
        op.drop_table(SHARES)
