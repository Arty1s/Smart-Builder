"""platform_alerts + problem_reports tables (internal dashboard).

Revision ID: 0016_platform_monitoring
Revises: 0015_integrations
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016_platform_monitoring"
down_revision = "0015_integrations"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    if not _has_table("platform_alerts"):
        op.create_table(
            "platform_alerts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("key", sa.String(191), nullable=False),
            sa.Column("open_key", sa.String(191), nullable=True, unique=True),
            sa.Column("severity", sa.String(16), nullable=False, server_default="warning"),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("detail", sa.Text(), nullable=True),
            sa.Column("occurrences", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_platform_alerts_key", "platform_alerts", ["key"])

    if not _has_table("problem_reports"):
        op.create_table(
            "problem_reports",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column(
                "execution_id", sa.Integer(), sa.ForeignKey("executions.id", ondelete="SET NULL"), nullable=True
            ),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("page", sa.String(255), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="open"),
            *_timestamps(),
        )
        op.create_index("ix_problem_reports_user_id", "problem_reports", ["user_id"])
        op.create_index("ix_problem_reports_status", "problem_reports", ["status"])


def downgrade() -> None:
    for name in ("problem_reports", "platform_alerts"):
        if _has_table(name):
            op.drop_table(name)
