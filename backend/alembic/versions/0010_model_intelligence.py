"""Model intelligence: lifecycle metadata + append-only outcome feedback.

Revision ID: 0010_model_intelligence
Revises: 0009_pgvector_memory

Additive, idempotent and SQLite-safe:

* ``models.lifecycle_status`` VARCHAR(32) default 'active'
* ``models.capability_tags`` JSON NULLABLE
* ``models.release_info`` JSON NULLABLE
* ``models.verified_at`` TIMESTAMP NULLABLE
* ``model_outcomes`` table with indexes on (model_id), (domain), (created_at)

Every step is guarded by inspector checks so re-running the revision (or
applying it to a schema created directly from ``Base.metadata``) is a no-op.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_model_intelligence"
down_revision = "0009_pgvector_memory"
branch_labels = None
depends_on = None


_OUTCOME_INDEXES: dict[str, list[str]] = {
    "ix_model_outcomes_model_id": ["model_id"],
    "ix_model_outcomes_domain": ["domain"],
    "ix_model_outcomes_created_at": ["created_at"],
}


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


def _indexes(table: str) -> set[str]:
    try:
        return {index["name"] for index in sa.inspect(_bind()).get_indexes(table)}
    except Exception:
        return set()


def _add_column(table: str, column: sa.Column) -> None:
    if column.name in _columns(table):
        return
    try:
        op.add_column(table, column)
    except Exception:
        pass


def upgrade() -> None:
    if _has_table("models"):
        _add_column(
            "models",
            sa.Column(
                "lifecycle_status",
                sa.String(32),
                nullable=True,
                server_default="active",
            ),
        )
        _add_column("models", sa.Column("capability_tags", sa.JSON(), nullable=True))
        _add_column("models", sa.Column("release_info", sa.JSON(), nullable=True))
        _add_column("models", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))

    if not _has_table("model_outcomes"):
        try:
            op.create_table(
                "model_outcomes",
                sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
                sa.Column("model_id", sa.Integer(), nullable=False),
                sa.Column("execution_id", sa.Integer(), nullable=True),
                sa.Column("domain", sa.String(128), nullable=True),
                sa.Column("success", sa.Boolean(), nullable=False),
                sa.Column("validation_status", sa.String(64), nullable=True),
                sa.Column("cost", sa.Float(), nullable=True),
                sa.Column("latency_ms", sa.Integer(), nullable=True),
                sa.Column("retries", sa.Integer(), nullable=False, server_default="0"),
                sa.Column("provider_error", sa.Boolean(), nullable=False, server_default=sa.false()),
                sa.Column(
                    "created_at",
                    sa.DateTime(timezone=True),
                    nullable=False,
                    server_default=sa.func.now(),
                ),
            )
        except Exception:
            pass

    if _has_table("model_outcomes"):
        existing = _indexes("model_outcomes")
        for name, columns in _OUTCOME_INDEXES.items():
            if name not in existing:
                try:
                    op.create_index(name, "model_outcomes", columns)
                except Exception:
                    pass


def downgrade() -> None:
    if _has_table("model_outcomes"):
        existing = _indexes("model_outcomes")
        for name in _OUTCOME_INDEXES:
            if name in existing:
                try:
                    op.drop_index(name, table_name="model_outcomes")
                except Exception:
                    pass
        try:
            op.drop_table("model_outcomes")
        except Exception:
            pass

    if _has_table("models"):
        for name in ("verified_at", "release_info", "capability_tags", "lifecycle_status"):
            if name in _columns("models"):
                try:
                    op.drop_column("models", name)
                except Exception:
                    pass
