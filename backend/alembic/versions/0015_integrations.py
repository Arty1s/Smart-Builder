"""integration_connections + integration_events tables (connectors).

Revision ID: 0015_integrations
Revises: 0014_operating_costs
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_integrations"
down_revision = "0014_operating_costs"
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
    if not _has_table("integration_connections"):
        op.create_table(
            "integration_connections",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "organization_id",
                sa.Integer(),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("kind", sa.String(64), nullable=False),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("status_detail", sa.Text(), nullable=True),
            sa.Column("config", sa.JSON(), nullable=True),
            sa.Column("encrypted_secret", sa.LargeBinary(), nullable=True),
            sa.Column("webhook_id", sa.String(64), nullable=False),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("webhook_id", name="uq_integration_connections_webhook_id"),
        )
        op.create_index(
            "ix_integration_connections_organization_id", "integration_connections", ["organization_id"]
        )
        op.create_index("ix_integration_connections_user_id", "integration_connections", ["user_id"])
        op.create_index(
            "ix_integration_connections_org_user", "integration_connections", ["organization_id", "user_id"]
        )
        op.create_index("ix_integration_connections_kind", "integration_connections", ["kind"])

    if not _has_table("integration_events"):
        op.create_table(
            "integration_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "connection_id",
                sa.Integer(),
                sa.ForeignKey("integration_connections.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("direction", sa.String(16), nullable=False, server_default="inbound"),
            sa.Column("event_type", sa.String(64), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="received"),
            sa.Column("external_ref", sa.String(255), nullable=True),
            sa.Column(
                "execution_id",
                sa.Integer(),
                sa.ForeignKey("executions.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("payload", sa.JSON(), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_integration_events_connection_id", "integration_events", ["connection_id"])
        op.create_index("ix_integration_events_execution_id", "integration_events", ["execution_id"])
        op.create_index(
            "ix_integration_events_conn_status", "integration_events", ["connection_id", "status"]
        )


def downgrade() -> None:
    if _has_table("integration_events"):
        op.drop_table("integration_events")
    if _has_table("integration_connections"):
        op.drop_table("integration_connections")
