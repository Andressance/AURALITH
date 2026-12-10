"""federation instances and replay nonces

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f7
Create Date: 2026-12-04 14:05:00.000000

The previous revision rebuilds whatever is missing by comparing the models with
the live schema, so on a database created after this change it already makes both
tables. This migration therefore adds only what is not there: on an instance that
was already migrated it creates them, and on a fresh one it is a no-op.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(inspector, name: str) -> bool:
    return name in inspector.get_table_names()


def _has_index(inspector, table: str, name: str) -> bool:
    return any(index['name'] == name for index in inspector.get_indexes(table))


def upgrade() -> None:
    inspector = inspect(op.get_bind())

    # Another Auralith instance this one is paired with. The shared secret signs
    # every request in both directions and never leaves the database.
    if not _has_table(inspector, 'remote_instances'):
        op.create_table(
            'remote_instances',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('instance_id', sa.String(length=64), nullable=False),
            sa.Column('base_url', sa.String(length=255), nullable=False),
            sa.Column('name', sa.String(length=120), nullable=True),
            sa.Column('secret', sa.String(length=128), nullable=True),
            sa.Column('status', sa.String(length=16), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('last_seen_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('instance_id', name='uq_remote_instance'),
        )
        op.create_index(
            'ix_remote_instances_instance_id', 'remote_instances', ['instance_id'], unique=False
        )
    elif not _has_index(inspector, 'remote_instances', 'ix_remote_instances_instance_id'):
        op.create_index(
            'ix_remote_instances_instance_id', 'remote_instances', ['instance_id'], unique=False
        )

    # One row per accepted nonce: a repeated one is a replay. Rows older than the
    # allowed clock skew are pruned, so the table only ever holds one window.
    if not _has_table(inspector, 'federation_nonces'):
        op.create_table(
            'federation_nonces',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('instance_id', sa.String(length=64), nullable=False),
            sa.Column('nonce', sa.String(length=64), nullable=False),
            sa.Column('seen_at', sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('instance_id', 'nonce', name='uq_federation_nonce'),
        )
        op.create_index(
            'ix_federation_nonces_instance_id', 'federation_nonces', ['instance_id'], unique=False
        )
        op.create_index(
            'ix_federation_nonces_seen_at', 'federation_nonces', ['seen_at'], unique=False
        )
    else:
        for name, columns in (
            ('ix_federation_nonces_instance_id', ['instance_id']),
            ('ix_federation_nonces_seen_at', ['seen_at']),
        ):
            if not _has_index(inspector, 'federation_nonces', name):
                op.create_index(name, 'federation_nonces', columns, unique=False)


def downgrade() -> None:
    inspector = inspect(op.get_bind())
    if _has_table(inspector, 'federation_nonces'):
        for name in ('ix_federation_nonces_seen_at', 'ix_federation_nonces_instance_id'):
            if _has_index(inspector, 'federation_nonces', name):
                op.drop_index(name, table_name='federation_nonces')
        op.drop_table('federation_nonces')
    if _has_table(inspector, 'remote_instances'):
        if _has_index(inspector, 'remote_instances', 'ix_remote_instances_instance_id'):
            op.drop_index('ix_remote_instances_instance_id', table_name='remote_instances')
        op.drop_table('remote_instances')
