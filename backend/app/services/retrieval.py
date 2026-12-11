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
import logging
import re
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models import Base
from app.services.embeddings import EMBEDDING_VERSION, cosine, embed

log = logging.getLogger(__name__)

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
    # Informational provider label (which provider wrote the embedding).
    # Migration 0009 adds this column with server_default 'hashv1'; the ORM
    # default keeps SQLite/dev databases (create_all) in sync.
    embedding_provider: Mapped[str | None] = mapped_column(String(64), default="hashv1", nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(timezone.utc), nullable=False
    )

    document: Mapped["MemoryDocument"] = relationship("MemoryDocument", back_populates="chunks")

    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_memory_chunks_doc_index"),
        Index("ix_memory_chunks_org", "organization_id"),
        Index("ix_memory_chunks_project", "project_id"),
        Index("ix_memory_chunks_org_project", "organization_id", "project_id"),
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

def _resolve_provider(provider=None):
    if provider is not None:
        return provider
    from app.services.embeddings_providers import get_embedding_provider

    return get_embedding_provider()


def _is_lsa(provider) -> bool:
    return hasattr(provider, "fit") and hasattr(provider, "fitted")


def _embed_texts(provider, texts: list[str], org_id: int | None = None) -> list[list[float]]:
    """Embed ``texts`` with ``provider``; LSA fits over the batch if needed."""
    if _is_lsa(provider) and not provider.fitted:
        provider.fit(list(texts), org_id=org_id)
    return [list(v) for v in provider.embed(list(texts))]


def _cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity; numpy fast path when available, else pure Python."""
    try:
        import numpy as _np

        xa = _np.asarray(a, dtype=_np.float64)
        xb = _np.asarray(b, dtype=_np.float64)
        na = float(_np.linalg.norm(xa))
        nb = float(_np.linalg.norm(xb))
        if na <= 0.0 or nb <= 0.0:
            return 0.0
        sim = float(xa @ xb / (na * nb))
        return max(-1.0, min(1.0, sim))
    except ImportError:
        return cosine(list(a), list(b))


def index_document(
    db,
    org_id: int,
    project_id: int | None,
    user_id: int | None,
    name: str,
    content: str,
    content_type: str = "text/plain",
    source: str = "upload",
    provider=None,
) -> MemoryDocument:
    """Chunk ``content``, embed each chunk and persist document + chunks."""
    active = _resolve_provider(provider)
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
    pieces = chunk_text(content or "")
    if _is_lsa(active):
        # Fit over the org corpus + new pieces so stored vectors live in one
        # consistent latent space per tenant.
        existing = [
            row[0]
            for row in db.query(MemoryChunk.text)
            .filter(MemoryChunk.organization_id == org_id)
            .order_by(MemoryChunk.id.asc())
            .all()
        ]
        active.fit(existing + pieces, org_id=org_id)
        vectors = [list(v) for v in active.embed(pieces)]
    else:
        vectors = [list(v) for v in active.embed(pieces)]
    for i, piece in enumerate(pieces):
        db.add(
            MemoryChunk(
                document_id=doc.id,
                organization_id=org_id,
                project_id=project_id,
                chunk_index=i,
                text=piece,
                token_est=estimate_tokens(piece),
                embedding=vectors[i] if i < len(vectors) else None,
                embedding_version=active.version,
                embedding_provider=getattr(active, "label", active.version),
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
    provider=None,
) -> list[dict]:
    """Tenant-isolated vector search over memory chunks.

    SQL level: ``organization_id`` always filtered; ``project_id`` filtered
    when given (global ``project_id IS NULL`` chunks remain visible inside
    the org). Ranking: cosine similarity in Python over the scoped rows.

    Rows whose ``embedding_version`` differs from the active provider's
    version are excluded (and logged) -- call :func:`needs_reindex` /
    :func:`reindex_org` to repair. Each hit carries the ``provider`` label.
    """
    if not query or not _query_meaningful(query):
        return []
    active = _resolve_provider(provider)
    q = db.query(MemoryChunk).filter(MemoryChunk.organization_id == org_id)
    if project_id is not None:
        q = q.filter(
            (MemoryChunk.project_id == project_id) | (MemoryChunk.project_id.is_(None))
        )
    rows = q.order_by(MemoryChunk.id.asc()).all()
    if not rows:
        return []
    current = [r for r in rows if (r.embedding_version or "") == active.version]
    stale = len(rows) - len(current)
    if stale:
        log.info(
            "retrieval: excluded %d stale chunk(s) for org %s "
            "(stored version != provider %s); run reindex",
            stale, org_id, active.version,
        )
    rows = current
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
    label = getattr(active, "label", active.version)
    if _is_lsa(active):
        # Latent spaces are corpus-dependent: fit over the tenant-scoped
        # corpus and embed query + candidates in that same space.
        texts = [r.text for r in rows]
        active.fit(texts, org_id=org_id)
        qvec = active.embed([query])[0]
        cvecs = active.embed(texts)
        scored = [
            (_cosine(qvec, cv), row) for cv, row in zip(cvecs, rows) if any(cv)
        ]
    else:
        qvec = active.embed([query])[0]
        scored = []
        for row in rows:
            emb = row.embedding
            if isinstance(emb, str):
                try:
                    emb = json.loads(emb)
                except (ValueError, TypeError):
                    emb = None
            if not emb:
                continue
            score = _cosine(qvec, list(emb))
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
                    "provider": label,
                }
            )
        return results
    scored = [(s, r) for s, r in scored if s >= min_score]
    scored.sort(key=lambda item: item[0], reverse=True)
    results = []
    for score, row in scored[: max(0, int(k))]:
        results.append(
            {
                "chunk_id": row.id,
                "document_id": row.document_id,
                "name": doc_names.get(row.document_id, ""),
                "text": row.text,
                "score": float(score),
                "project_id": row.project_id,
                "provider": label,
            }
        )
    return results


def needs_reindex(db, provider=None, org_id: int | None = None) -> dict:
    """Count chunks whose embedding predates the active provider version."""
    active = _resolve_provider(provider)
    q = db.query(MemoryChunk)
    if org_id is not None:
        q = q.filter(MemoryChunk.organization_id == org_id)
    total = q.count()
    mismatched = (
        q.filter(MemoryChunk.embedding_version != active.version).count()
        if total
        else 0
    )
    return {
        "provider": getattr(active, "label", active.version),
        "version": active.version,
        "org_id": org_id,
        "total": total,
        "mismatched": mismatched,
        "needs_reindex": bool(mismatched),
    }


def reindex_org(db, org_id: int, provider=None, batch: int = 64) -> dict:
    """Rewrite an org's chunk embeddings with the active provider.

    Only chunks whose ``embedding_version`` differs (or whose embedding is
    missing) are rewritten, so reruns are no-ops (idempotent).
    """
    active = _resolve_provider(provider)
    rows = (
        db.query(MemoryChunk)
        .filter(MemoryChunk.organization_id == org_id)
        .order_by(MemoryChunk.id.asc())
        .all()
    )
    todo = [r for r in rows if (r.embedding_version or "") != active.version or not r.embedding]
    label = getattr(active, "label", active.version)
    if _is_lsa(active) and todo:
        active.fit([r.text for r in rows], org_id=org_id)
    rewritten = 0
    step = max(1, int(batch))
    for i in range(0, len(todo), step):
        chunk = todo[i : i + step]
        vectors = active.embed([r.text for r in chunk])
        for row, vec in zip(chunk, vectors):
            row.embedding = list(vec)
            row.embedding_version = active.version
            row.embedding_provider = label
            rewritten += 1
        db.commit()
    return {
        "provider": label,
        "version": active.version,
        "org_id": org_id,
        "total": len(rows),
        "reindexed": rewritten,
    }


__all__ = [
    "CHUNK_CHARS",
    "CHUNK_OVERLAP",
    "MemoryChunk",
    "MemoryDocument",
    "chunk_text",
    "delete_document",
    "estimate_tokens",
    "index_document",
    "needs_reindex",
    "reindex_org",
    "search",
]
