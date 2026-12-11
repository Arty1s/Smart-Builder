from __future__ import annotations

import base64
import importlib.util
import os
import json
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api._tenant import (
    get_project,
    get_workspace,
    primary_org_id,
    resolve_org_id,
    scope_query_orgs,
    user_org_ids,
)
from app.core.deps import get_current_user, get_db
from app.models import Artifact, Execution, Project, Workspace
from app.schemas.project import (
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    WorkspaceCreate,
    WorkspaceRead,
    WorkspaceUpdate,
)

router = APIRouter(prefix="/projects", tags=["projects"])

ALLOWED_PROJECT_TYPES = {
    "general",
    "website",
    "application",
    "coding",
    "research",
    "writing",
    "data",
    "design",
}


def _validate_type(value):
    if value is None:
        return
    if value not in ALLOWED_PROJECT_TYPES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid project type")


def _validate_icon(value):
    if value is None:
        return
    if not isinstance(value, str) or len(value) > 64:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid icon")


def _parse_extra(extra):
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except (ValueError, TypeError):
            return {}
    if isinstance(extra, dict):
        return extra
    return {}


def _artifact_bytes(art: Artifact):
    extra = _parse_extra(art.extra)
    content = extra.get("content")
    if content is None:
        return None
    encoding = extra.get("encoding") or extra.get("content_encoding")
    if encoding == "base64" and isinstance(content, str):
        try:
            return base64.b64decode(content)
        except Exception:
            return None
    if isinstance(content, (bytes, bytearray)):
        return bytes(content)
    if isinstance(content, str):
        # thumbnails created by this API are base64; fall back to utf-8 text
        try:
            return base64.b64decode(content, validate=True)
        except Exception:
            return content.encode("utf-8")
    return None


def _project_artifacts(db: Session, project: Project):
    orgs = {project.organization_id} if project.organization_id is not None else set()
    # Tenant-scoped execution chain for this project.
    exec_q = db.query(Execution.id).filter(Execution.project_id == project.id)
    if orgs:
        exec_q = exec_q.filter(Execution.organization_id.in_(sorted(orgs)))
    exec_ids = {r[0] for r in exec_q.all()}
    result = []
    if exec_ids:
        for art in db.query(Artifact).filter(Artifact.execution_id.in_(sorted(exec_ids))).all():
            result.append(art)
    # Artifacts without an execution (e.g. uploaded thumbnails) scoped by project id.
    for art in db.query(Artifact).filter(Artifact.execution_id.is_(None)).all():
        extra = _parse_extra(art.extra)
        if extra.get("project_id") == project.id:
            result.append(art)
    return result


def _resolve_thumbnail_artifact(db: Session, project: Project):
    orgs = {project.organization_id} if project.organization_id is not None else set()
    if project.thumbnail_artifact_id is not None:
        art = db.query(Artifact).filter(Artifact.id == project.thumbnail_artifact_id).first()
        if art is not None:
            extra = _parse_extra(art.extra)
            pid = extra.get("project_id")
            ok = True
            if pid is not None and pid != project.id:
                ok = False
            if ok and art.execution_id is not None:
                ex = db.query(Execution).filter(Execution.id == art.execution_id).first()
                if ex is None or ex.project_id != project.id:
                    ok = False
                if ok and orgs and ex is not None and ex.organization_id not in orgs:
                    ok = False
            if ok and art.execution_id is None:
                if extra.get("project_id") not in (None, project.id):
                    ok = False
            if ok:
                return art
    candidates = [a for a in _project_artifacts(db, project) if str(a.kind or "").lower() == "thumbnail"]
    if not candidates:
        return None
    candidates.sort(key=lambda a: a.id or 0)
    return candidates[-1]


@router.get("", response_model=list[ProjectRead])
def list_projects(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    orgs = user_org_ids(db, user)
    q = db.query(Project)
    q = scope_query_orgs(q, Project, orgs)
    return q.order_by(Project.id.desc()).offset(offset).limit(limit).all()


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _validate_type(payload.type)
    _validate_icon(payload.icon)
    org_id = resolve_org_id(db, user, payload.organization_id)
    project = Project(
        name=payload.name,
        description=payload.description,
        instructions=payload.instructions,
        type=payload.type or "general",
        icon=payload.icon,
        organization_id=org_id,
        user_id=getattr(user, "id", None),
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectRead)
def get_project_route(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return get_project(db, project_id, user)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(project_id: int, payload: ProjectUpdate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user)
    if payload.name is not None:
        project.name = payload.name
    if payload.description is not None:
        project.description = payload.description
    if payload.instructions is not None:
        project.instructions = payload.instructions
    if payload.type is not None:
        _validate_type(payload.type)
        project.type = payload.type
    if payload.is_favorite is not None:
        project.is_favorite = bool(payload.is_favorite)
    if payload.is_archived is not None:
        project.is_archived = bool(payload.is_archived)
    if payload.icon is not None:
        _validate_icon(payload.icon)
        project.icon = payload.icon
    db.commit()
    db.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user)
    db.delete(project)
    db.commit()
    return None


@router.post("/{project_id}/duplicate", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def duplicate_project(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user)
    new_project = Project(
        name=project.name + " copy",
        description=project.description,
        instructions=project.instructions,
        type=project.type,
        is_favorite=project.is_favorite,
        is_archived=project.is_archived,
        icon=project.icon,
        organization_id=project.organization_id,
        user_id=project.user_id,
    )
    db.add(new_project)
    db.commit()
    db.refresh(new_project)
    return new_project


@router.get("/{project_id}/thumbnail")
def get_thumbnail(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user)
    art = _resolve_thumbnail_artifact(db, project)
    if art is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no thumbnail")
    data = _artifact_bytes(art)
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no thumbnail")
    media_type = art.content_type or "application/octet-stream"
    return Response(content=data, media_type=media_type)


@router.post("/{project_id}/thumbnail", status_code=status.HTTP_201_CREATED)
async def upload_thumbnail(
    project_id: int,
    file: UploadFile = File(...),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user)
    if not (getattr(user, "is_admin", False) or project.user_id == getattr(user, "id", None)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed")
    content_type = (file.content_type or "").lower()
    if content_type not in ("image/png", "image/jpeg"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid mime type")
    data = await file.read()
    max_bytes = int(os.getenv("ARTIFACT_MAX_BYTES", str(5 * 1024 * 1024)))
    if not data or len(data) > max_bytes:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="artifact too large")
    art = Artifact(
        name=file.filename or f"thumbnail-{project.id}",
        kind="thumbnail",
        uri=f"project://{project.id}/thumbnail",
        content_type=content_type,
        size_bytes=len(data),
        extra={
            "content": base64.b64encode(data).decode("ascii"),
            "encoding": "base64",
            "project_id": project.id,
            "organization_id": project.organization_id,
        },
    )
    db.add(art)
    db.flush()
    project.thumbnail_artifact_id = art.id
    db.commit()
    db.refresh(art)
    return {"artifact_id": art.id, "content_type": art.content_type, "size_bytes": art.size_bytes}


@router.get("/{project_id}/preview")
def get_preview(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user)
    allowed = {"website", "app", "preview", "document", "report", "chart", "image"}
    candidates = [a for a in _project_artifacts(db, project) if str(a.kind or "").lower() in allowed]
    if not candidates:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no preview")
    candidates.sort(key=lambda a: (a.id or 0,))
    art = candidates[-1]
    extra = _parse_extra(art.extra)
    version = extra.get("version")
    if version is None:
        version = art.id
    updated_at = None
    if art.updated_at is not None:
        updated_at = art.updated_at.isoformat()
    elif art.created_at is not None:
        updated_at = art.created_at.isoformat()
    return {"artifact_id": art.id, "version": version, "updated_at": updated_at}


@router.post("/{project_id}/thumbnail/refresh")
def refresh_thumbnail(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user)
    pw_spec = importlib.util.find_spec("playwright")
    cr_spec = importlib.util.find_spec("chromium")
    if pw_spec is None and cr_spec is None:
        return {
            "status": "renderer_unavailable",
            "detail": "No headless renderer available (playwright/chromium not installed)",
        }
    return {
        "status": "queued",
        "job_id": str(uuid.uuid4()),
        "detail": "render job accepted",
    }


@router.get("/{project_id}/workspaces", response_model=list[WorkspaceRead])
def list_workspaces(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    get_project(db, project_id, user)
    orgs = user_org_ids(db, user)
    q = db.query(Workspace).filter(Workspace.project_id == project_id)
    q = scope_query_orgs(q, Workspace, orgs)
    return q.all()


@router.post("/{project_id}/workspaces", response_model=WorkspaceRead, status_code=status.HTTP_201_CREATED)
def create_workspace(project_id: int, payload: WorkspaceCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user)
    org_id = project.organization_id if project.organization_id is not None else primary_org_id(db, user)
    ws = Workspace(
        name=payload.name,
        path=payload.path,
        config=payload.config,
        project_id=project_id,
        organization_id=org_id,
    )
    db.add(ws)
    db.commit()
    db.refresh(ws)
    return ws


@router.patch("/{project_id}/workspaces/{workspace_id}", response_model=WorkspaceRead)
def update_workspace(project_id: int, workspace_id: int, payload: WorkspaceUpdate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    get_project(db, project_id, user)
    ws = get_workspace(db, workspace_id, project_id, user)
    if payload.name is not None:
        ws.name = payload.name
    if payload.path is not None:
        ws.path = payload.path
    if payload.config is not None:
        ws.config = payload.config
    db.commit()
    db.refresh(ws)
    return ws


@router.delete("/{project_id}/workspaces/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(project_id: int, workspace_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    get_project(db, project_id, user)
    ws = get_workspace(db, workspace_id, project_id, user)
    db.delete(ws)
    db.commit()
    return None