"""contact_messages table (website contact form).

Revision ID: 0017_contact_messages
Revises: 0016_platform_monitoring
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017_contact_messages"
down_revision = "0016_platform_monitoring"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _has_table("contact_messages"):
        return
    op.create_table(
        "contact_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(120), nullable=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("topic", sa.String(32), nullable=False, server_default="question"),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="new"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_contact_messages_status", "contact_messages", ["status"])


def downgrade() -> None:
    if _has_table("contact_messages"):
        op.drop_table("contact_messages")
