"""project gallery fields (type, favorite, archived, icon, thumbnail)

Revision ID: 0005_project_gallery
Revises: 0004_product_fields
Create Date: 2026-12-08
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_project_gallery"
down_revision = "0004_product_fields"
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
    if not _has_column("projects", "type"):
        op.add_column(
            "projects",
            sa.Column("type", sa.String(32), nullable=False, server_default=sa.text("'general'")),
        )
    if not _has_column("projects", "is_favorite"):
        op.add_column(
            "projects",
            sa.Column("is_favorite", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        )
    if not _has_column("projects", "is_archived"):
        op.add_column(
            "projects",
            sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        )
    if not _has_column("projects", "icon"):
        op.add_column("projects", sa.Column("icon", sa.String(64), nullable=True))
    if not _has_column("projects", "thumbnail_artifact_id"):
        # batch mode: SQLite cannot ALTER in a FK constraint; batch uses
        # copy-and-move there and plain ADD COLUMN elsewhere.
        with op.batch_alter_table("projects") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "thumbnail_artifact_id",
                    sa.Integer(),
                    sa.ForeignKey("artifacts.id", ondelete="SET NULL"),
                    nullable=True,
                ),
            )


def downgrade() -> None:
    for col in ("thumbnail_artifact_id", "icon", "is_archived", "is_favorite", "type"):
        if _has_column("projects", col):
            op.drop_column("projects", col)