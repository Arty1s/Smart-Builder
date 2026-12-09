from __future__ import annotations

import base64
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api._tenant import get_artifact, get_execution, user_org_ids
from app.core.deps import get_current_user, get_db
from app.models import Artifact

router = APIRouter(prefix="/artifacts", tags=["artifacts"])


def _decode_content(extra: dict, content_type: str | None) -> tuple[bytes | None, str]:
    """Return (raw bytes, text form) for stored artifact content.

    Thumbnails uploaded via the projects API store base64 with an explicit
    ``encoding`` flag; worker payloads store plain text. Decode only when the
    flag says base64, or when the payload validates as base64 *and* the
    declared type is binary (images etc.) — never guess for text.
    """
    content = extra.get("content") if isinstance(extra, dict) else None
    if content is None:
        return None, ""
    if isinstance(content, (dict, list)):
        return None, json.dumps(content)
    text = content if isinstance(content, str) else str(content)
    encoding = extra.get("encoding") if isinstance(extra, dict) else None
    wants_bytes = (content_type or "").split(";")[0].strip().lower() not in (
        "", "text/plain", "text/markdown", "text/html", "application/json",
    )
    if encoding == "base64" or (wants_bytes and text):
        try:
            return base64.b64decode(text, validate=True), ""
        except Exception:
            pass
    return None, text


def _artifact_to_dict(art: Artifact) -> dict[str, Any]:
    extra = art.extra or {}
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except ValueError:
            extra = {"raw": extra}
    content = extra.get("content") if isinstance(extra, dict) else None
    return {
        "id": art.id,
        "execution_id": art.execution_id,
        "task_id": art.task_id,
        "name": art.name,
        "kind": art.kind,
        "uri": art.uri,
        "content_type": art.content_type,
        "size_bytes": art.size_bytes,
        "has_content": content is not None,
        "created_at": art.created_at.isoformat() if art.created_at else None,
    }


@router.get("", response_model=list[dict])
def list_artifacts(
    execution_id: int | None = None,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    orgs = user_org_ids(db, user)
    q = db.query(Artifact)
    if execution_id is not None:
        ex = get_execution(db, execution_id, user)
        if ex.organization_id not in orgs:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found")
        q = q.filter(Artifact.execution_id == execution_id)
    else:
        # tenant-scope via executions
        allowed_exec_ids = [
            r[0] for r in db.query(__import__("app.models", fromlist=["Execution"]).Execution.id)
            .filter(__import__("app.models", fromlist=["Execution"]).Execution.organization_id.in_(sorted(orgs)))
            .all()
        ] if orgs else []
        q = q.filter(Artifact.execution_id.in_(allowed_exec_ids)) if allowed_exec_ids else q.filter(False)
    rows = q.order_by(Artifact.id.desc()).all()
    return [_artifact_to_dict(a) for a in rows]


@router.get("/executions/{execution_id}", response_model=list[dict])
def list_execution_artifacts(execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    get_execution(db, execution_id, user)
    rows = (
        db.query(Artifact)
        .filter(Artifact.execution_id == execution_id)
        .order_by(Artifact.id.asc())
        .all()
    )
    return [_artifact_to_dict(a) for a in rows]


@router.get("/{artifact_id}")
def get_artifact_meta(artifact_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    art = get_artifact(db, artifact_id, user)
    return _artifact_to_dict(art)


@router.get("/{artifact_id}/download")
def download_artifact(artifact_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    art = get_artifact(db, artifact_id, user)
    extra = art.extra or {}
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except ValueError:
            extra = {}
    content = extra.get("content") if isinstance(extra, dict) else None
    if content is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact content not available")
    raw, text = _decode_content(extra if isinstance(extra, dict) else {}, art.content_type)
    body = raw if raw is not None else text.encode("utf-8")
    media_type = art.content_type or "text/plain"
    # Sanitize filename: use an opaque id-based name to avoid header injection
    # and path traversal (SEC-015).
    filename = f"artifact-{art.id}"
    return Response(
        content=body if isinstance(body, (bytes, bytearray)) else str(body).encode("utf-8"),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{artifact_id}/content")
def get_artifact_content(artifact_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    art = get_artifact(db, artifact_id, user)
    extra = art.extra or {}
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except ValueError:
            extra = {}
    content = extra.get("content") if isinstance(extra, dict) else None
    if content is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact content not available")
    raw, text = _decode_content(extra if isinstance(extra, dict) else {}, art.content_type)
    return {
        "id": art.id,
        "name": art.name,
        "content_type": art.content_type,
        "content": text if raw is None else None,
        "is_binary": raw is not None,
    }
