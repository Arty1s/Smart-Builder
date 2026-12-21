"""operating_costs table for the platform owner analytics dashboard.

Revision ID: 0014_operating_costs
Revises: 0013_file_versions
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014_operating_costs"
down_revision = "0013_file_versions"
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
    if _has_table("operating_costs"):
        return
    op.create_table(
        "operating_costs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("vendor", sa.String(64), nullable=False, server_default="other"),
        sa.Column("category", sa.String(32), nullable=False, server_default="subscription"),
        sa.Column("amount_usd", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("billing_period", sa.String(16), nullable=False, server_default="monthly"),
        sa.Column("allowance_usd", sa.Numeric(12, 2), nullable=True),
        sa.Column("starts_on", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_on", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_operating_costs_vendor", "operating_costs", ["vendor"])


def downgrade() -> None:
    if _has_table("operating_costs"):
        op.drop_index("ix_operating_costs_vendor", table_name="operating_costs")
        op.drop_table("operating_costs")
