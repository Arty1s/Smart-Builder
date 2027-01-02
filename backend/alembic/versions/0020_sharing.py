"""Project collaborators, invite links and public share links.

Revision ID: 0020_sharing
Revises: 0019_site_content
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0020_sharing"
down_revision = "0019_site_content"
branch_labels = None
depends_on = None

TABLES = ("share_links", "project_invites", "project_members")


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _ref(name: str, target: str, ondelete: str = "CASCADE", nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.Integer(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    when = sa.DateTime(timezone=True)
    if not _has_table("project_members"):
        op.create_table(
            "project_members",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            _ref("project_id", "projects.id", nullable=False),
            _ref("user_id", "users.id", nullable=False),
            sa.Column("role", sa.String(16), nullable=False),
            *_timestamps(),
            sa.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
        )
        op.create_index("ix_project_members_user_id", "project_members", ["user_id"])
    if not _has_table("project_invites"):
        op.create_table(
            "project_invites",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            _ref("project_id", "projects.id", nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("role", sa.String(16), nullable=False),
            sa.Column("email", sa.String(255), nullable=True),
            _ref("created_by", "users.id", "SET NULL"),
            sa.Column("expires_at", when, nullable=False),
            sa.Column("accepted_at", when, nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_project_invites_project_id", "project_invites", ["project_id"])
    if not _has_table("share_links"):
        op.create_table(
            "share_links",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("token", sa.String(64), nullable=False, unique=True),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("title", sa.String(255), nullable=False),
            _ref("organization_id", "organizations.id"),
            _ref("created_by", "users.id", "SET NULL"),
            _ref("project_id", "projects.id"),
            _ref("conversation_id", "conversations.id"),
            _ref("artifact_id", "artifacts.id"),
            sa.Column("project_file_id", sa.Integer(), nullable=True),
            sa.Column("upto_message_id", sa.Integer(), nullable=True),
            sa.Column("content", sa.Text(), nullable=True),
            sa.Column("language", sa.String(16), nullable=True),
            sa.Column("views", sa.Integer(), nullable=False),
            sa.Column("revoked_at", when, nullable=True),
            *_timestamps(),
        )
        for col in ("organization_id", "created_by", "project_id", "conversation_id"):
            op.create_index(f"ix_share_links_{col}", "share_links", [col])


def downgrade() -> None:
    for name in TABLES:
        if _has_table(name):
            op.drop_table(name)
