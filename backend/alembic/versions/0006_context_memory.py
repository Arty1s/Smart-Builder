"""context memory tables (memory_documents, memory_chunks)

Revision ID: 0006_context_memory
Revises: 0005_project_gallery
Create Date: 2026-12-10
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_context_memory"
down_revision = "0005_project_gallery"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    try:
        return name in insp.get_table_names()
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
    if not _has_table("memory_documents"):
        op.create_table(
            "memory_documents",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("organization_id", sa.Integer(), nullable=True, index=True),
            sa.Column("project_id", sa.Integer(), nullable=True, index=True),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("content_type", sa.String(128), nullable=True),
            sa.Column("source", sa.String(128), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="ready"),
            sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Index("ix_memory_documents_org", "organization_id"),
            sa.Index("ix_memory_documents_project", "project_id"),
        )
    if not _has_table("memory_chunks"):
        op.create_table(
            "memory_chunks",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "document_id",
                sa.Integer(),
                sa.ForeignKey("memory_documents.id", ondelete="CASCADE"),
                nullable=False,
                index=True,
            ),
            sa.Column("organization_id", sa.Integer(), nullable=True, index=True),
            sa.Column("project_id", sa.Integer(), nullable=True, index=True),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("token_est", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("embedding", sa.JSON(), nullable=True),
            sa.Column(
                "embedding_version",
                sa.String(32),
                nullable=False,
                server_default="hashv1",
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("document_id", "chunk_index", name="uq_memory_chunks_doc_index"),
            sa.Index("ix_memory_chunks_org", "organization_id"),
            sa.Index("ix_memory_chunks_project", "project_id"),
        )


def downgrade() -> None:
    if _has_table("memory_chunks"):
        op.drop_table("memory_chunks")
    if _has_table("memory_documents"):
        op.drop_table("memory_documents")
