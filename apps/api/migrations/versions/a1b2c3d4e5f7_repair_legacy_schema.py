"""repair legacy databases the baseline recorded without migrating

Revision ID: a1b2c3d4e5f7
Revises: e5f6a7b8c9d0
Create Date: 2026-11-30 16:40:00.000000

The baseline migration records itself on a database that already has a ``users``
table instead of creating the schema, so a database that predates Alembic keeps
the columns and tables it started with. The Supabase standby was one: it never
got ``users.display_name`` nor the ``invitations`` table, and the API died at
import with ``column users.display_name does not exist`` as soon as it had to
run on that database.

This migration compares the models with the live schema and adds whatever is
missing, so every database ends up complete no matter how old it is.
"""

from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect

from apps.api.models import Base

revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    existing = set(inspector.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            table.create(bind)
            continue
        present = {column["name"] for column in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in present:
                continue
            # Added without NOT NULL: the table already has rows and the model
            # fills the value for new ones.
            type_sql = column.type.compile(dialect=bind.dialect)
            op.execute(
                f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {type_sql}'
            )


def downgrade() -> None:
    # Nothing to undo: what this adds is the rest of the schema, which the API
    # needs to start at all.
    pass
