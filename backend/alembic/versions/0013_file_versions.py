"""project_file_versions table for persistent multi-file continuity.

Revision ID: 0013_file_versions
Revises: 0012_usage_tokens_nullable
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013_file_versions"
down_revision = "0012_usage_tokens_nullable"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    try:
        return name in insp.get_table_names()
    except Exception:
        return False


def upgrade() -> None:
    if _has_table("project_file_versions"):
        return
    op.create_table(
        "project_file_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("file_id", sa.Integer(), nullable=False, index=True),
        sa.Column("project_id", sa.Integer(), nullable=False, index=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(1024), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("execution_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    if _has_table("project_file_versions"):
        op.drop_table("project_file_versions")