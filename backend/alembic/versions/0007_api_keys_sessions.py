"""API keys, auth tokens and browser sessions (Team3 security milestone).

Revision ID: 0007_api_keys_sessions
Revises: 0006_context_memory
Create Date: 2026-12-10

Security contract (audit findings SEC-005/SEC-011/SEC-013):

* API keys are stored as SHA-256 hashes only; a short prefix is kept for
  display/lookup. The raw ``sk_live_<32>`` secret is shown exactly once.
* Email-verification / password-reset tokens are single-use, hashed, expiring.
* User sessions are tracked server-side so password resets and logout can
  revoke them (refresh-token revocation alone leaves access JWTs alive).
* ``users.is_verified`` defaults to false and does not block login.

All operations are idempotent (``_has_table`` / ``_has_column`` guards) and
SQLite-safe (FK-affecting column additions use ``batch_alter_table``).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_api_keys_sessions"
down_revision = "0006_context_memory"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    bind = op.get_bind()
    try:
        return sa.inspect(bind).has_table(table)
    except Exception:
        return False


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    try:
        cols = [c["name"] for c in sa.inspect(bind).get_columns(table)]
    except Exception:
        return False
    return column in cols


def upgrade() -> None:
    if not _has_table("api_keys"):
        op.create_table(
            "api_keys",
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
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("name", sa.String(255), nullable=False),
            # First 12 characters of the raw secret: "sk_live_" + 4 chars.
            sa.Column("key_prefix", sa.String(12), nullable=False),
            sa.Column("key_hash", sa.String(64), nullable=False),
            sa.Column("scopes", sa.JSON(), nullable=False, server_default=sa.text("'[\"read\", \"execute\"]'")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Index("ix_api_keys_org", "organization_id"),
            sa.Index("ix_api_keys_user", "user_id"),
            sa.Index("ix_api_keys_prefix", "key_prefix"),
            sa.UniqueConstraint("key_hash", name="uq_api_keys_hash"),
        )

    if not _has_table("auth_tokens"):
        op.create_table(
            "auth_tokens",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("kind", sa.String(32), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Index("ix_auth_tokens_user", "user_id"),
            sa.Index("ix_auth_tokens_kind", "kind"),
            sa.UniqueConstraint("token_hash", name="uq_auth_tokens_hash"),
        )

    if not _has_table("user_sessions"):
        op.create_table(
            "user_sessions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("session_id", sa.String(64), nullable=False),
            sa.Column("user_agent", sa.String(512), nullable=True),
            sa.Column("ip", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Index("ix_user_sessions_user", "user_id"),
            sa.UniqueConstraint("session_id", name="uq_user_sessions_id"),
        )

    if _has_table("users") and not _has_column("users", "is_verified"):
        # No FK involved, but batch mode keeps this SQLite-safe and consistent
        # with the other additive revisions in this chain.
        with op.batch_alter_table("users") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "is_verified",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("0"),
                )
            )


def downgrade() -> None:
    # Drop in reverse dependency order.
    if _has_table("user_sessions"):
        op.drop_table("user_sessions")
    if _has_table("auth_tokens"):
        op.drop_table("auth_tokens")
    if _has_table("api_keys"):
        op.drop_table("api_keys")
    if _has_column("users", "is_verified"):
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_column("is_verified")
