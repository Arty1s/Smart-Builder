"""Project memory store: document indexing, chunking and tenant-safe retrieval.

Tables (see ``alembic/versions/0006_context_memory.py``):
- ``memory_documents``: one row per uploaded document.
- ``memory_chunks``: one row per text chunk with a stored hash embedding.

The ORM classes live here (NOT in ``app/models.py``, which is owned by
another team); they are registered on the shared ``Base`` so
``Base.metadata.create_all`` (dev/test) picks them up, while the alembic
migration owns production DDL.

Tenant rule: every query filters ``organization_id`` at SQL level; project
scoping additionally filters ``project_id`` at SQL level. Re-ranking by
cosine similarity happens in Python over the tenant-scoped rows only.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models import Base
from app.services.embeddings import EMBEDDING_VERSION, cosine, embed

CHUNK_CHARS = 800
CHUNK_OVERLAP = 100

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?\n])\s+")


def estimate_tokens(text: str | None) -> int:
    """Token estimate used everywhere in this module: ``len // 4``."""
    if not text:
        return 0
    return len(text) // 4


class MemoryDocument(Base):
    __tablename__ = "memory_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    organization_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="ready", nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(timezone.utc), nullable=False
    )

    chunks: Mapped[list["MemoryChunk"]] = relationship(
        "MemoryChunk",
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_memory_documents_org", "organization_id"),
        Index("ix_memory_documents_project", "project_id"),
    )


class MemoryChunk(Base):
    __tablename__ = "memory_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("memory_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_est: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)
    embedding_version: Mapped[str] = mapped_column(String(32), default=EMBEDDING_VERSION, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(timezone.utc), nullable=False
    )

    document: Mapped["MemoryDocument"] = relationship("MemoryDocument", back_populates="chunks")

    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_memory_chunks_doc_index"),
        Index("ix_memory_chunks_org", "organization_id"),
        Index("ix_memory_chunks_project", "project_id"),
    )


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------

def _hard_split(text: str, max_chars: int, overlap: int) -> list[str]:
    parts: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + max_chars, n)
        parts.append(text[start:end])
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return [p for p in (s.strip() for s in parts) if p]


def chunk_text(
    content: str,
    max_chars: int = CHUNK_CHARS,
    overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """Split ``content`` into ~``max_chars`` chunks with ``overlap`` chars.

    Splits on sentence boundaries where possible; over-long sentences are
    hard-split. Consecutive chunks share a ``overlap``-char tail so no
    sentence context is lost at boundaries.
    """
    if not content or not content.strip():
        return []
    text = content.strip()
    if len(text) <= max_chars:
        return [text]
    sentences = [s for s in (p.strip() for p in _SENT_SPLIT_RE.split(text)) if s]
    if not sentences:
        return _hard_split(text, max_chars, overlap)
    chunks: list[str] = []
    current = ""
    for sent in sentences:
        if len(sent) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            for part in _hard_split(sent, max_chars, overlap):
                if current:
                    tail = current[-overlap:] if len(current) > overlap else current
                    candidate = (tail + " " + part).strip()
                    if len(candidate) <= max_chars + overlap:
                        current = candidate
                    else:
                        chunks.append(current)
                        current = part
                else:
                    current = part
            continue
        candidate = (current + " " + sent).strip() if current else sent
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(current)
            tail = current[-overlap:] if len(current) > overlap else current
            current = (tail + " " + sent).strip()
            while len(current) > max_chars + overlap:
                chunks.append(current[:max_chars])
                current = current[max_chars - overlap :]
        else:
            current = sent
    if current:
        chunks.append(current)
    return [c for c in chunks if c]


# ---------------------------------------------------------------------------
# Index / delete / search
# ---------------------------------------------------------------------------

def index_document(
    db,
    org_id: int,
    project_id: int | None,
    user_id: int | None,
    name: str,
    content: str,
    content_type: str = "text/plain",
    source: str = "upload",
) -> MemoryDocument:
    """Chunk ``content``, embed each chunk and persist document + chunks."""
    doc = MemoryDocument(
        organization_id=org_id,
        project_id=project_id,
        user_id=user_id,
        name=name,
        content_type=content_type,
        source=source,
        status="ready",
        token_count=estimate_tokens(content),
    )
    db.add(doc)
    db.flush()  # assign doc.id
    for i, piece in enumerate(chunk_text(content or "")):
        db.add(
            MemoryChunk(
                document_id=doc.id,
                organization_id=org_id,
                project_id=project_id,
                chunk_index=i,
                text=piece,
                token_est=estimate_tokens(piece),
                embedding=embed(piece),
                embedding_version=EMBEDDING_VERSION,
            )
        )
    db.commit()
    db.refresh(doc)
    return doc


def delete_document(db, doc_id: int, org_id: int, project_id: int | None = None) -> bool:
    """Delete a document and its chunks (tenant-scoped). Returns True if removed."""
    q = db.query(MemoryDocument).filter(
        MemoryDocument.id == doc_id,
        MemoryDocument.organization_id == org_id,
    )
    if project_id is not None:
        q = q.filter(MemoryDocument.project_id == project_id)
    doc = q.first()
    if doc is None:
        return False
    # Explicit child delete: reliable on SQLite regardless of FK pragmas.
    db.query(MemoryChunk).filter(MemoryChunk.document_id == doc.id).delete()
    db.delete(doc)
    db.commit()
    return True


def _query_meaningful(query: str) -> bool:
    alnum = sum(1 for ch in query if ch.isalnum())
    return alnum >= 3


def search(
    db,
    query: str,
    org_id: int,
    project_id: int | None = None,
    k: int = 8,
    min_score: float = 0.15,
) -> list[dict]:
    """Tenant-isolated vector search over memory chunks.

    SQL level: ``organization_id`` always filtered; ``project_id`` filtered
    when given (global ``project_id IS NULL`` chunks remain visible inside
    the org). Ranking: cosine similarity in Python over the scoped rows.
    """
    if not query or not _query_meaningful(query):
        return []
    q = db.query(MemoryChunk).filter(MemoryChunk.organization_id == org_id)
    if project_id is not None:
        q = q.filter(
            (MemoryChunk.project_id == project_id) | (MemoryChunk.project_id.is_(None))
        )
    rows = q.order_by(MemoryChunk.id.asc()).all()
    if not rows:
        return []
    doc_names: dict[int, str] = {}
    doc_ids = {r.document_id for r in rows}
    if doc_ids:
        for did, dname in (
            db.query(MemoryDocument.id, MemoryDocument.name)
            .filter(MemoryDocument.id.in_(sorted(doc_ids)))
            .all()
        ):
            doc_names[int(did)] = str(dname)
    qvec = embed(query)
    scored: list[tuple[float, object]] = []
    for row in rows:
        emb = row.embedding
        if isinstance(emb, str):
            try:
                emb = json.loads(emb)
            except (ValueError, TypeError):
                emb = None
        if not emb:
            continue
        score = cosine(qvec, list(emb))
        if score >= min_score:
            scored.append((score, row))
    scored.sort(key=lambda item: item[0], reverse=True)
    results: list[dict] = []
    for score, row in scored[: max(0, int(k))]:
        results.append(
            {
                "chunk_id": row.id,
                "document_id": row.document_id,
                "name": doc_names.get(row.document_id, ""),
                "text": row.text,
                "score": float(score),
                "project_id": row.project_id,
            }
        )
    return results


__all__ = [
    "CHUNK_CHARS",
    "CHUNK_OVERLAP",
    "MemoryChunk",
    "MemoryDocument",
    "chunk_text",
    "delete_document",
    "estimate_tokens",
    "index_document",
    "search",
]
