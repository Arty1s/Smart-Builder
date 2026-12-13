"""Feedback quality columns on model_outcomes.

Revision ID: 0011_feedback_quality
Revises: 0010_model_intelligence

Additive, idempotent and SQLite-safe (batch mode):

* ``model_outcomes.outcome_kind`` VARCHAR(32) NULLABLE
* ``model_outcomes.user_rating`` INTEGER NULLABLE
* ``model_outcomes.accepted`` BOOLEAN NULLABLE
* ``model_outcomes.regenerated`` BOOLEAN NOT NULL DEFAULT FALSE
* ``model_outcomes.corrected`` BOOLEAN NOT NULL DEFAULT FALSE
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011_feedback_quality"
down_revision = "0010_model_intelligence"
branch_labels = None
depends_on = None


_NEW_COLUMNS = (
    ("outcome_kind", sa.Column("outcome_kind", sa.String(32), nullable=True)),
    ("user_rating", sa.Column("user_rating", sa.Integer(), nullable=True)),
    ("accepted", sa.Column("accepted", sa.Boolean(), nullable=True)),
    ("regenerated", sa.Column("regenerated", sa.Boolean(), nullable=False, server_default=sa.false())),
    ("corrected", sa.Column("corrected", sa.Boolean(), nullable=False, server_default=sa.false())),
)


def _bind():
    return op.get_bind()


def _has_table(table: str) -> bool:
    try:
        return table in sa.inspect(_bind()).get_table_names()
    except Exception:
        return False


def _columns(table: str) -> set[str]:
    try:
        return {column["name"] for column in sa.inspect(_bind()).get_columns(table)}
    except Exception:
        return set()


def upgrade() -> None:
    if not _has_table("model_outcomes"):
        return
    existing = _columns("model_outcomes")
    with op.batch_alter_table("model_outcomes") as batch_op:
        for name, column in _NEW_COLUMNS:
            if name in existing:
                continue
            try:
                batch_op.add_column(column)
            except Exception:
                pass


def downgrade() -> None:
    if not _has_table("model_outcomes"):
        return
    existing = _columns("model_outcomes")
    with op.batch_alter_table("model_outcomes") as batch_op:
        for name, _ in reversed(_NEW_COLUMNS):
            if name not in existing:
                continue
            try:
                batch_op.drop_column(name)
            except Exception:
                pass