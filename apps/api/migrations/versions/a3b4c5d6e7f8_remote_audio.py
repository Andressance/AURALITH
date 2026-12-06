"""remote audio grants, peer features and per-share audio permission

Revision ID: a3b4c5d6e7f8
Revises: f9a0b1c2d3e4
Create Date: 2026-12-05

Guarded like the previous revisions: a fresh database may already have these
columns through the repair migration, and a missing column must not stop an
upgrade that has already created the rest.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "a3b4c5d6e7f8"
down_revision: Union[str, Sequence[str], None] = "f9a0b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GRANTS = "remote_audio_grants"
INSTANCES = "remote_instances"
SHARES = "remote_playlist_shares"


def _create_grants() -> None:
    op.create_table(
        GRANTS,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("instance_id", sa.String(length=64), nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("listener_key", sa.String(length=32), nullable=False),
        sa.Column(
            "playlist_id",
            sa.Integer(),
            sa.ForeignKey("playlists.id"),
            nullable=False,
        ),
        sa.Column(
            "track_id",
            sa.Integer(),
            sa.ForeignKey("tracks.id"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("token_hash", name="uq_remote_audio_grant_token"),
    )
    for name, columns in (
        ("ix_remote_audio_grants_instance_id", ["instance_id"]),
        ("ix_remote_audio_grants_user_id", ["user_id"]),
        ("ix_remote_audio_grants_listener_key", ["listener_key"]),
        ("ix_remote_audio_grants_playlist_id", ["playlist_id"]),
        ("ix_remote_audio_grants_track_id", ["track_id"]),
        ("ix_remote_audio_grants_expires_at", ["expires_at"]),
        ("ix_remote_audio_grants_listener", ["user_id", "instance_id", "listener_key"]),
        ("ix_remote_audio_grants_resource", ["playlist_id", "track_id"]),
    ):
        op.create_index(name, GRANTS, columns)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    if GRANTS not in tables:
        _create_grants()
    instance_columns = {column["name"] for column in inspector.get_columns(INSTANCES)}
    if "features" not in instance_columns:
        op.add_column(
            INSTANCES,
            sa.Column("features", sa.Text(), nullable=False, server_default="[]"),
        )
    share_columns = {column["name"] for column in inspector.get_columns(SHARES)}
    if "allow_audio" not in share_columns:
        op.add_column(
            SHARES,
            sa.Column(
                "allow_audio",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    if GRANTS in tables:
        op.drop_table(GRANTS)
    instance_columns = {column["name"] for column in inspector.get_columns(INSTANCES)}
    if "features" in instance_columns:
        with op.batch_alter_table(INSTANCES) as batch:
            batch.drop_column("features")
    share_columns = {column["name"] for column in inspector.get_columns(SHARES)}
    if "allow_audio" in share_columns:
        with op.batch_alter_table(SHARES) as batch:
            batch.drop_column("allow_audio")
