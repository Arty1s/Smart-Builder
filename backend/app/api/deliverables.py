"""Deliverables API: generate, store, preview and archive real files.

Every endpoint is authenticated and tenant-scoped through :mod:`app.api._tenant`.
Files are written to disk, stored as ``Artifact(kind="file")`` rows and served
back as a real streamed zip — no endpoint merely describes an artifact.
"""

from __future__ import annotations

import hashlib
import io
import json
import mimetypes
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, status, FastAPI
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api._tenant import (
    get_artifact,
    get_execution,
    get_project,
    primary_org_id,
    user_org_ids,
)
from app.core.deps import get_current_user, get_db
from app.models import Artifact, Execution, ExecutionStatus

from app.services import deliverables as deliverables_service

try:
    from app.services import storage as storage_module
except Exception:  # pragma: no cover - optional storage backend
    storage_module = None

router = APIRouter(prefix="/deliverables", tags=["deliverables"])

MAX_INLINE_BYTES = 200_000
PREVIEW_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
_CHUNK_BYTES = 64 * 1024


class SiteRequest(BaseModel):
    spec: dict[str, Any] = Field(default_factory=dict)
    project_id: int | None = None


class ReportRequest(BaseModel):
    kind: str = "business"
    spec: dict[str, Any] = Field(default_factory=dict)
    project_id: int | None = None


def _get_storage():
    if storage_module is not None:
        return storage_module.get_storage()
    from app.services.storage import get_storage as _get_storage_impl

    return _get_storage_impl()


def _extra(art: Artifact) -> dict[str, Any]:
    raw = art.extra
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _content_type(name: str) -> str:
    guessed = mimetypes.guess_type(name)[0]
    return guessed or "text/plain"


def _resolve_org(db: Session, user: Any, project_id: int | None) -> tuple[int, Any | None]:
    orgs = user_org_ids(db, user)
    project = get_project(db, project_id, user) if project_id is not None else None
    org_id = getattr(project, "organization_id", None) if project is not None else None
    if org_id is None:
        org_id = primary_org_id(db, user)
    if org_id is None or int(org_id) not in orgs:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No accessible organization for this deliverable",
        )
    return int(org_id), project


def _workspace(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def _write_files(files: dict[str, str], workspace: Path) -> list[Path]:
    """Write a name -> content mapping into a workspace, rejecting traversal."""
    written: list[Path] = []
    for name in sorted(files):
        raw = str(name).replace("\\", "/")
        parsed = PurePosixPath(raw)
        if not raw or "\x00" in raw or parsed.is_absolute() or ".." in parsed.parts:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsafe deliverable filename: {name!r}",
            )
        target = (workspace / raw).resolve()
        if not target.is_relative_to(workspace.resolve()):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Deliverable path escapes workspace: {name!r}",
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        content = files[name]
        target.write_text(content if isinstance(content, str) else str(content), encoding="utf-8")
        written.append(target)
    return written


def _create_execution(
    db: Session, *, org_id: int, project: Any | None, user: Any, label: str
) -> Execution:
    execution = Execution(
        organization_id=org_id,
        project_id=getattr(project, "id", None),
        user_id=getattr(user, "id", None),
        status=ExecutionStatus.CREATED,
        prompt=f"deliverable:{label}",
    )
    db.add(execution)
    db.flush()
    return execution


def _persist(
    db: Session,
    *,
    paths: list[Path],
    workspace: Path,
    execution: Execution,
    org_id: int,
    project_id: int | None,
    label: str,
) -> list[dict[str, Any]]:
    """Store each real file as a tenant-owned artifact and return its metadata."""
    results: list[dict[str, Any]] = []
    for path in sorted(paths):
        name = path.relative_to(workspace).as_posix()
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        content_type = _content_type(name)
        extra: dict[str, Any] = {
            "workspace_path": str(workspace),
            "organization_id": org_id,
            "project_id": project_id,
            "deliverable": label,
            "sha256": digest,
        }
        if len(data) <= MAX_INLINE_BYTES:
            try:
                extra["content"] = data.decode("utf-8")
            except UnicodeDecodeError:
                key = f"org-{org_id}/deliverables/{execution.id}/{name}"
                _get_storage().put(key, data, content_type)
                extra["storage_key"] = key
        else:
            key = f"org-{org_id}/deliverables/{execution.id}/{name}"
            _get_storage().put(key, data, content_type)
            extra["storage_key"] = key
        artifact = Artifact(
            execution_id=execution.id,
            name=name,
            kind="file",
            uri=str(path),
            content_type=content_type,
            size_bytes=len(data),
            extra=extra,
        )
        db.add(artifact)
        db.flush()
        results.append(
            {
                "id": artifact.id,
                "name": name,
                "bytes": len(data),
                "sha256": digest,
            }
        )
    db.commit()
    return results


def _artifact_data(art: Artifact) -> bytes | None:
    extra = _extra(art)
    content = extra.get("content")
    if isinstance(content, str):
        return content.encode("utf-8")
    if isinstance(content, (bytes, bytearray)):
        return bytes(content)
    if content is not None:
        return json.dumps(content).encode("utf-8")
    key = extra.get("storage_key")
    if key:
        try:
            return _get_storage().get(str(key))
        except Exception:
            return None
    return None


def _scope_artifacts(db: Session, scope: int, user: Any) -> list[Artifact]:
    """Resolve an execution OR project scope, then tenant-check every artifact."""
    try:
        get_execution(db, scope, user)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_404_NOT_FOUND:
            raise
        try:
            get_project(db, scope, user)
        except HTTPException:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Deliverable scope not found",
            ) from None
        # Project scope: artifacts carry the project id in ``extra`` even when
        # they also belong to a generated execution. Filter in Python because
        # the tenant guard below must run for every candidate anyway.
        rows = [
            art
            for art in db.query(Artifact).order_by(Artifact.id.asc()).all()
            if _extra(art).get("project_id") == scope
        ]
    else:
        rows = (
            db.query(Artifact)
            .filter(Artifact.execution_id == scope)
            .order_by(Artifact.id.asc())
            .all()
        )
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No deliverable artifacts found for this scope",
        )
    # Reuse the tenant guard for every artifact (fail closed).
    return [get_artifact(db, art.id, user) for art in rows]


def _archive_name(name: str) -> str:
    raw = str(name).replace("\\", "/")
    parsed = PurePosixPath(raw)
    if parsed.is_absolute() or ".." in parsed.parts or "\x00" in raw:
        return parsed.name or "artifact"
    return raw.lstrip("/")


@router.post("/site")
def create_site(payload: SiteRequest, user=Depends(get_current_user), db: Session = Depends(get_db)):
    spec = payload.spec or {}
    project_id = payload.project_id
    org_id, project = _resolve_org(db, user, project_id)

    workspace = _workspace("deliverable_site_")
    written = deliverables_service.produce_static_site(spec, workspace)
    validation = deliverables_service.validate_static_site(workspace)

    execution = _create_execution(
        db, org_id=org_id, project=project, user=user, label="site"
    )
    files = _persist(
        db,
        paths=written,
        workspace=workspace,
        execution=execution,
        org_id=org_id,
        project_id=project_id,
        label="site",
    )
    return {
        "files": files,
        "validation": validation,
        "execution_id": execution.id,
        "project_id": project_id,
        "organization_id": org_id,
        "workspace_path": str(workspace),
        "download_zip_url": f"/deliverables/{execution.id}/archive",
    }


@router.post("/report")
def create_report(
    payload: ReportRequest, user=Depends(get_current_user), db: Session = Depends(get_db)
):
    spec = payload.spec or {}
    org_id, project = _resolve_org(db, user, payload.project_id)
    workspace = _workspace("deliverable_report_")
    documents = deliverables_service.produce_documents(payload.kind, spec)
    written = _write_files(documents, workspace)
    execution = _create_execution(
        db, org_id=org_id, project=project, user=user, label="report"
    )
    files = _persist(
        db,
        paths=written,
        workspace=workspace,
        execution=execution,
        org_id=org_id,
        project_id=payload.project_id,
        label="report",
    )
    return {
        "files": files,
        "execution_id": execution.id,
        "project_id": payload.project_id,
        "organization_id": org_id,
        "workspace_path": str(workspace),
        "download_zip_url": f"/deliverables/{execution.id}/archive",
    }


@router.get("/{scope}/archive")
def archive_deliverable(
    scope: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    artifacts = _scope_artifacts(db, scope, user)
    entries: list[tuple[str, bytes]] = []
    missing: list[str] = []
    used: set[str] = set()
    for art in artifacts:
        data = _artifact_data(art)
        if data is None:
            missing.append(art.name)
            continue
        name = _archive_name(art.name)
        if name in used:
            stem, dot, suffix = name.rpartition(".")
            name = f"{stem or 'file'}-{art.id}{dot}{suffix}"
        used.add(name)
        entries.append((name, data))
    if missing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Missing artifact content: " + ", ".join(missing),
        )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    payload = buffer.getvalue()

    def stream() -> Iterator[bytes]:
        for offset in range(0, len(payload), _CHUNK_BYTES):
            yield payload[offset : offset + _CHUNK_BYTES]

    return StreamingResponse(
        stream(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="deliverable-{scope}.zip"',
            "Content-Length": str(len(payload)),
        },
    )


@router.get("/site/{artifact_id}/preview")
def preview_site(
    artifact_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    art = get_artifact(db, artifact_id, user)
    extra = _extra(art)
    if extra.get("deliverable") != "site" or not str(art.name).endswith("index.html"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Site preview not found"
        )
    data = _artifact_data(art)
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Missing artifact content: " + str(art.name),
        )
    return Response(
        content=data,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Security-Policy": PREVIEW_CSP,
            "X-Content-Type-Options": "nosniff",
        },
    )


def register(app: FastAPI) -> None:
    """Convenience hook for wiring this router into an application."""
    app.include_router(router)


__all__ = ["router", "PREVIEW_CSP", "MAX_INLINE_BYTES", "register"]
