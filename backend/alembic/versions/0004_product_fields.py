"""project instructions + conversation pinned (product completion)

Revision ID: 0004_product_fields
Revises: 0003_refresh_tokens
Create Date: 2026-12-08
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_product_fields"
down_revision = "0003_refresh_tokens"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    try:
        cols = [c["name"] for c in insp.get_columns(table)]
    except Exception:
        return False
    return column in cols


def upgrade() -> None:
    # 0002 used Base.metadata.create_all, so fresh installs may already have
    # these columns. Add only when missing (supports both fresh and upgraded DBs).
    if not _has_column("projects", "instructions"):
        op.add_column("projects", sa.Column("instructions", sa.Text(), nullable=True))
    if not _has_column("conversations", "pinned"):
        op.add_column(
            "conversations",
            sa.Column("pinned", sa.Boolean(), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    if _has_column("conversations", "pinned"):
        op.drop_column("conversations", "pinned")
    if _has_column("projects", "instructions"):
        op.drop_column("projects", "instructions")
