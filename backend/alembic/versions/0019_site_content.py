"""Blog articles, shipped updates and newsletters.

Revision ID: 0019_site_content
Revises: 0018_social_hub
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0019_site_content"
down_revision = "0018_social_hub"
branch_labels = None
depends_on = None

TABLES = ("newsletter_sends", "newsletter_subscribers", "newsletters", "shipped_updates", "site_articles")


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _author() -> sa.Column:
    return sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    when = sa.DateTime(timezone=True)
    if not _has_table("site_articles"):
        op.create_table(
            "site_articles",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("slug", sa.String(120), nullable=False, unique=True),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("summary", sa.String(400), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("cover", sa.String(64), nullable=True),
            sa.Column("media", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("published_at", when, nullable=True),
            _author(),
            *_timestamps(),
        )
    if not _has_table("shipped_updates"):
        op.create_table(
            "shipped_updates",
            sa.Column("number", sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column("title", sa.String(300), nullable=False),
            sa.Column("details", sa.Text(), nullable=False),
            sa.Column("shipped_at", when, nullable=False),
            sa.Column("used_at", when, nullable=True),
            *_timestamps(),
        )
    if not _has_table("newsletters"):
        op.create_table(
            "newsletters",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("subject", sa.String(200), nullable=False),
            sa.Column("preview", sa.String(200), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("scheduled_at", when, nullable=True),
            sa.Column("sent_at", when, nullable=True),
            _author(),
            *_timestamps(),
        )
    if not _has_table("newsletter_subscribers"):
        op.create_table(
            "newsletter_subscribers",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("email", sa.String(255), nullable=False, unique=True),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("token", sa.String(64), nullable=False, unique=True),
            sa.Column("asked_at", when, nullable=True),
            sa.Column("confirmed_at", when, nullable=True),
            sa.Column("unsubscribed_at", when, nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_newsletter_subscribers_status", "newsletter_subscribers", ["status"])
    if not _has_table("newsletter_sends"):
        op.create_table(
            "newsletter_sends",
            sa.Column("newsletter_id", sa.Integer(), sa.ForeignKey("newsletters.id", ondelete="CASCADE"), primary_key=True),
            sa.Column(
                "subscriber_id", sa.Integer(), sa.ForeignKey("newsletter_subscribers.id", ondelete="CASCADE"), primary_key=True
            ),
            sa.Column("sent_at", when, nullable=False),
        )


def downgrade() -> None:
    for name in TABLES:
        if _has_table(name):
            op.drop_table(name)
