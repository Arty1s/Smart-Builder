"""pgvector memory column + embedding provider label.

Revision ID: 0009_pgvector_memory
Revises: 0008_billing_lifecycle

- Tries ``CREATE EXTENSION IF NOT EXISTS vector`` on PostgreSQL (guarded;
  ignored on SQLite or when the extension is unavailable).
- Adds ``memory_chunks.embedding_vec vector(1536)`` NULLABLE only when the
  backend is PostgreSQL *and* the vector extension is present (checked via
  inspector + pg_extension). The Python search path never requires this
  column (JSON embedding + Python cosine rerank remain the portable path).
- Adds ``memory_chunks.embedding_provider`` VARCHAR(64) with server default
  'hashv1' (both dialects; inspector-guarded, idempotent).
- Adds index on ``memory_chunks(organization_id, project_id)`` (guarded).

Downgrade drops what upgrade added, each step guarded. Fully idempotent.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009_pgvector_memory"
down_revision = "0008_billing_lifecycle"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    bind = op.get_bind()
    try:
        return table in sa.inspect(bind).get_table_names()
    except Exception:
        return False


def _columns(table: str) -> set[str]:
    bind = op.get_bind()
    try:
        return {c["name"] for c in sa.inspect(bind).get_columns(table)}
    except Exception:
        return set()


def _indexes(table: str) -> set[str]:
    bind = op.get_bind()
    try:
        return {i["name"] for i in sa.inspect(bind).get_indexes(table)}
    except Exception:
        return set()


def _vector_available() -> bool:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return False
    try:
        row = bind.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).fetchone()
    except Exception:
        return False
    return row is not None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Only attempt the extension when the server ships it (the stock
        # postgres image does not). A failed DDL statement would abort the
        # whole PostgreSQL transaction, so run it inside a savepoint.
        available = bind.execute(
            sa.text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
        ).fetchone()
        if available is not None:
            try:
                with bind.begin_nested():
                    bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
            except Exception:
                pass
    if not _has_table("memory_chunks"):
        return
    cols = _columns("memory_chunks")
    if "embedding_vec" not in cols and _vector_available():
        try:
            op.execute("ALTER TABLE memory_chunks ADD COLUMN embedding_vec vector(1536)")
        except Exception:
            pass
    if "embedding_provider" not in _columns("memory_chunks"):
        try:
            op.add_column(
                "memory_chunks",
                sa.Column("embedding_provider", sa.String(64), nullable=True, server_default="hashv1"),
            )
        except Exception:
            pass
    if "ix_memory_chunks_org_project" not in _indexes("memory_chunks"):
        try:
            op.create_index(
                "ix_memory_chunks_org_project",
                "memory_chunks",
                ["organization_id", "project_id"],
            )
        except Exception:
            pass


def downgrade() -> None:
    if not _has_table("memory_chunks"):
        return
    if "ix_memory_chunks_org_project" in _indexes("memory_chunks"):
        try:
            op.drop_index("ix_memory_chunks_org_project", table_name="memory_chunks")
        except Exception:
            pass
    if "embedding_provider" in _columns("memory_chunks"):
        try:
            op.drop_column("memory_chunks", "embedding_provider")
        except Exception:
            pass
    if "embedding_vec" in _columns("memory_chunks"):
        try:
            op.execute("ALTER TABLE memory_chunks DROP COLUMN embedding_vec")
        except Exception:
            try:
                op.drop_column("memory_chunks", "embedding_vec")
            except Exception:
                pass
