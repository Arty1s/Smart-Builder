"""Nullable token usage columns on usage_records (unknown != 0).

Revision ID: 0012_usage_tokens_nullable
Revises: 0011_feedback_quality

Provider responses that do not expose token counts must record UNKNOWN
usage (NULL), never 0.  ``input_tokens``/``output_tokens`` become nullable
(batch mode for SQLite table rebuild).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012_usage_tokens_nullable"
down_revision = "0011_feedback_quality"
branch_labels = None
depends_on = None


def _bind():
    return op.get_bind()


def _has_table(table: str) -> bool:
    try:
        return table in sa.inspect(_bind()).get_table_names()
    except Exception:
        return False


def _nullable(table: str, column: str) -> bool | None:
    try:
        for col in sa.inspect(_bind()).get_columns(table):
            if col["name"] == column:
                return bool(col["nullable"])
    except Exception:
        return None
    return None


def upgrade() -> None:
    if not _has_table("usage_records"):
        return
    if _nullable("usage_records", "input_tokens") is False or _nullable("usage_records", "output_tokens") is False:
        with op.batch_alter_table("usage_records") as batch_op:
            batch_op.alter_column("input_tokens", existing_type=sa.Integer(), nullable=True)
            batch_op.alter_column("output_tokens", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    if not _has_table("usage_records"):
        return
    if _nullable("usage_records", "input_tokens") is True or _nullable("usage_records", "output_tokens") is True:
        with op.batch_alter_table("usage_records") as batch_op:
            batch_op.alter_column("input_tokens", existing_type=sa.Integer(), nullable=False, server_default="0")
            batch_op.alter_column("output_tokens", existing_type=sa.Integer(), nullable=False, server_default="0")
