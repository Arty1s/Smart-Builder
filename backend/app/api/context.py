"""Project memory API (Context Builder surface).

All routes are nested under ``/projects/{project_id}``; the project lookup
goes through :func:`app.api._tenant.get_project`, so cross-org access
yields 404 and unauthenticated access yields 401 via ``get_current_user``.

Raw embeddings are NEVER returned by any endpoint.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api._tenant import get_project
from app.core.deps import get_current_user, get_db
from app.services.context_builder import ContextBuilder
from app.services.retrieval import (
    MemoryChunk,
    MemoryDocument,
    delete_document,
    index_document,
    search,
)

router = APIRouter(prefix="/projects/{project_id}", tags=["context"])

MAX_CONTENT_BYTES = 200 * 1024


class DocumentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1)
    content_type: str = Field(default="text/plain", max_length=128)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    k: int = Field(default=8, ge=1, le=50)


def _readable_chunks(db: Session, doc: MemoryDocument) -> list[dict]:
    rows = (
        db.query(MemoryChunk)
        .filter(MemoryChunk.document_id == doc.id)
        .order_by(MemoryChunk.chunk_index.asc())
        .all()
    )
    return [
        {
            "chunk_id": r.id,
            "chunk_index": r.chunk_index,
            "text": r.text,
            "token_est": r.token_est,
            "embedding_version": r.embedding_version,
        }
        for r in rows
    ]


@router.post("/documents", status_code=status.HTTP_201_CREATED)
def create_document(
    project_id: int,
    payload: DocumentCreate,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "editor")
    size = len(payload.content.encode("utf-8"))
    if size > MAX_CONTENT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="document too large (max 200KB)",
        )
    doc = index_document(
        db,
        org_id=project.organization_id,
        project_id=project.id,
        user_id=getattr(user, "id", None),
        name=payload.name.strip(),
        content=payload.content,
        content_type=payload.content_type or "text/plain",
        source="api",
    )
    return {
        "id": doc.id,
        "name": doc.name,
        "content_type": doc.content_type,
        "status": doc.status,
        "token_count": doc.token_count,
        "project_id": doc.project_id,
    }


@router.get("/documents")
def list_documents(
    project_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "viewer")
    docs = (
        db.query(MemoryDocument)
        .filter(
            MemoryDocument.organization_id == project.organization_id,
            MemoryDocument.project_id == project.id,
        )
        .order_by(MemoryDocument.id.desc())
        .all()
    )
    # No content/chunks/embeddings in the list view.
    return [
        {
            "id": d.id,
            "name": d.name,
            "content_type": d.content_type,
            "source": d.source,
            "status": d.status,
            "token_count": d.token_count,
            "project_id": d.project_id,
        }
        for d in docs
    ]


@router.get("/documents/{document_id}/chunks")
def read_chunks(
    project_id: int,
    document_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "viewer")
    doc = (
        db.query(MemoryDocument)
        .filter(
            MemoryDocument.id == document_id,
            MemoryDocument.organization_id == project.organization_id,
            MemoryDocument.project_id == project.id,
        )
        .first()
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return _readable_chunks(db, doc)


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_document(
    project_id: int,
    document_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "editor")
    ok = delete_document(db, document_id, project.organization_id, project_id=project.id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return None


@router.post("/search")
def search_documents(
    project_id: int,
    payload: SearchRequest,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "viewer")
    return search(db, payload.query, project.organization_id, project_id=project.id, k=payload.k)


@router.get("/context-preview")
def context_preview(
    project_id: int,
    task: str = Query(min_length=1),
    budget_tokens: int = Query(default=3000, ge=1, le=32000),
    conversation_id: int | None = Query(default=None),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user)
    bundle = ContextBuilder.build(
        db,
        user=user,
        task=task,
        budget_tokens=budget_tokens,
        project_id=project.id,
        conversation_id=conversation_id,
    )
    # Segments carry kind/text/tokens (+chunk refs for memory); never embeddings.
    return {
        "project_id": project.id,
        "segments": bundle.segments,
        "tokens_used": bundle.tokens_used,
        "budget_tokens": budget_tokens,
        "excluded": bundle.excluded,
        "memory_used": bundle.memory_used,
    }


__all__ = ["router"]
