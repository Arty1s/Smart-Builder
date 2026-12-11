"""billing lifecycle tables (billing_events, invoices, subscription fields)

Revision ID: 0008_billing_lifecycle
Revises: 0007_api_keys_sessions
Create Date: 2026-12-10
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008_billing_lifecycle"
down_revision = "0007_api_keys_sessions"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    try:
        return table in insp.get_table_names()
    except Exception:
        return False


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    try:
        cols = [c["name"] for c in insp.get_columns(table)]
    except Exception:
        return False
    return column in cols


def upgrade() -> None:
    if not _has_table("billing_events"):
        op.create_table(
            "billing_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("provider", sa.String(64), nullable=True),
            sa.Column("event_id", sa.String(255), nullable=False),
            sa.Column("type", sa.String(128), nullable=True),
            sa.Column("payload", sa.JSON(), nullable=True),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.UniqueConstraint("event_id", name="uq_billing_events_event_id"),
        )
        try:
            op.create_index("ix_billing_events_event_id", "billing_events", ["event_id"], unique=True)
        except Exception:
            pass

    if not _has_table("invoices"):
        op.create_table(
            "invoices",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("organization_id", sa.Integer(), nullable=True, index=True),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
            sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
            sa.Column("amount_eur", sa.Numeric(12, 2), nullable=False, server_default=sa.text("0")),
            sa.Column("status", sa.String(32), nullable=False, server_default=sa.text("'pending'")),
            sa.Column("provider_ref", sa.String(255), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
        )
        try:
            op.create_index("ix_invoices_organization_id", "invoices", ["organization_id"])
        except Exception:
            pass

    # Add columns to subscriptions if missing.
    if _has_table("subscriptions"):
        if not _has_column("subscriptions", "provider"):
            op.add_column("subscriptions", sa.Column("provider", sa.String(64), nullable=True))
        if not _has_column("subscriptions", "provider_ref"):
            op.add_column("subscriptions", sa.Column("provider_ref", sa.String(255), nullable=True))
        if not _has_column("subscriptions", "current_period_end"):
            op.add_column("subscriptions", sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True))
        if not _has_column("subscriptions", "cancel_at_period_end"):
            op.add_column(
                "subscriptions",
                sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            )
        if not _has_column("subscriptions", "status"):
            op.add_column(
                "subscriptions",
                sa.Column("status", sa.String(32), nullable=False, server_default=sa.text("'active'")),
            )


def downgrade() -> None:
    if _has_table("subscriptions"):
        for col in ("cancel_at_period_end", "current_period_end", "provider_ref", "provider"):
            if _has_column("subscriptions", col):
                try:
                    op.drop_column("subscriptions", col)
                except Exception:
                    pass
    if _has_table("invoices"):
        try:
            op.drop_table("invoices")
        except Exception:
            pass
    if _has_table("billing_events"):
        try:
            op.drop_table("billing_events")
        except Exception:
            pass