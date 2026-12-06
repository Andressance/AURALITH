"""Remote profile visibility and statistics

Revision ID: f8a9b0c1d2e3
Revises: e7f8a9b0c1d2
Create Date: 2026-12-06
"""

from alembic import op
import sqlalchemy as sa

revision = "f8a9b0c1d2e3"
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None

USERS = "users"


def _columns(bind) -> set[str]:
    return {column["name"] for column in sa.inspect(bind).get_columns(USERS)}


def upgrade() -> None:
    bind = op.get_bind()
    columns = _columns(bind)
    if "remote_profile_visibility" not in columns:
        op.add_column(
            USERS,
            sa.Column("remote_profile_visibility", sa.String(16), nullable=True),
        )
    if "remote_profile_stats" not in columns:
        op.add_column(
            USERS,
            sa.Column("remote_profile_stats", sa.Boolean(), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    columns = _columns(bind)
    with op.batch_alter_table(USERS) as batch:
        if "remote_profile_stats" in columns:
            batch.drop_column("remote_profile_stats")
        if "remote_profile_visibility" in columns:
            batch.drop_column("remote_profile_visibility")
