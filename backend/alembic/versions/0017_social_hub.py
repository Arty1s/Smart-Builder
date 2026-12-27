"""Social hub: accounts, posts, deliveries and settings.

Revision ID: 0017_social_hub
Revises: 0016_platform_monitoring
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017_social_hub"
down_revision = "0016_platform_monitoring"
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
    if not _has_table("social_accounts"):
        op.create_table(
            "social_accounts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("platform", sa.String(32), nullable=False),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("page_url", sa.String(1024), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="logged_out"),
            sa.Column("publish_mode", sa.String(16), nullable=False, server_default="auto"),
            sa.Column("encrypted_session", sa.LargeBinary(), nullable=True),
            sa.Column("session_saved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_published_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_social_accounts_platform", "social_accounts", ["platform"])

    if not _has_table("social_posts"):
        op.create_table(
            "social_posts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("title", sa.String(255), nullable=True),
            sa.Column("body", sa.Text(), nullable=False, server_default=""),
            sa.Column("link", sa.String(2048), nullable=True),
            sa.Column("media", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
            sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_social_posts_status_scheduled", "social_posts", ["status", "scheduled_at"])

    if not _has_table("social_deliveries"):
        op.create_table(
            "social_deliveries",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("post_id", sa.Integer(), sa.ForeignKey("social_posts.id", ondelete="CASCADE"), nullable=False),
            sa.Column(
                "account_id", sa.Integer(), sa.ForeignKey("social_accounts.id", ondelete="CASCADE"), nullable=False
            ),
            sa.Column("body_override", sa.Text(), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("detail", sa.Text(), nullable=True),
            sa.Column("external_url", sa.String(2048), nullable=True),
            sa.Column("screenshot", sa.LargeBinary(), nullable=True),
            sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            *_timestamps(),
            sa.UniqueConstraint("post_id", "account_id", name="uq_social_deliveries_post_account"),
        )
        op.create_index("ix_social_deliveries_post_id", "social_deliveries", ["post_id"])
        op.create_index("ix_social_deliveries_account_id", "social_deliveries", ["account_id"])
        op.create_index("ix_social_deliveries_status", "social_deliveries", ["status"])

    if not _has_table("social_settings"):
        op.create_table(
            "social_settings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()),
            *_timestamps(),
        )


def downgrade() -> None:
    for name in ("social_settings", "social_deliveries", "social_posts", "social_accounts"):
        if _has_table(name):
            op.drop_table(name)
