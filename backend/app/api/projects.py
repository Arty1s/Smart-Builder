from __future__ import annotations

import base64
import importlib.util
import os
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api._tenant import (
    get_project,
    get_workspace,
    member_project_ids,
    primary_org_id,
    project_role,
    resolve_org_id,
    user_org_ids,
)
from app.core.deps import get_current_user, get_db
from app.models import Artifact, Execution, Project, ProjectMember, User, Workspace
from app.services import project_files as pf
from app.services.audit import log_event
from app.services.people import display_name
from app.services.storage import get_storage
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


def _with_people(db: Session, projects: list[Project], user) -> list[Project]:
    """Add who the project belongs to, what this person may do, and how many collaborators it has."""
    if not projects:
        return projects
    ids = [p.id for p in projects]
    counts = dict(
        db.query(ProjectMember.project_id, func.count(ProjectMember.id))
        .filter(ProjectMember.project_id.in_(ids))
        .group_by(ProjectMember.project_id)
        .all()
    )
    owners = {u.id: display_name(u) for u in db.query(User).filter(User.id.in_({p.user_id for p in projects}))}
    for p in projects:
        p.role = project_role(db, p, user) or "viewer"
        p.owner_name = owners.get(p.user_id)
        p.member_count = counts.get(p.id, 0)
    return projects


@router.get("", response_model=list[ProjectRead])
def list_projects(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    orgs = user_org_ids(db, user)
    q = db.query(Project).filter(
        or_(Project.organization_id.in_(sorted(orgs)), Project.id.in_(member_project_ids(db, user)))
    )
    return _with_people(db, q.order_by(Project.id.desc()).offset(offset).limit(limit).all(), user)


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
    return _with_people(db, [get_project(db, project_id, user, "viewer")], user)[0]


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(project_id: int, payload: ProjectUpdate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user, "editor")
    # Starring and archiving change the owner's own list.
    if payload.is_favorite is not None or payload.is_archived is not None:
        get_project(db, project_id, user)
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
    return _with_people(db, [project], user)[0]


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
    project = get_project(db, project_id, user, "viewer")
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
    project = get_project(db, project_id, user, "viewer")
    allowed = {"website", "app", "preview", "document", "report", "chart", "image", "deliverable"}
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
    get_project(db, project_id, user, "viewer")
    return db.query(Workspace).filter(Workspace.project_id == project_id).all()


@router.post("/{project_id}/workspaces", response_model=WorkspaceRead, status_code=status.HTTP_201_CREATED)
def create_workspace(project_id: int, payload: WorkspaceCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user, "editor")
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
    get_project(db, project_id, user, "editor")
    ws = get_workspace(db, workspace_id, project_id, user, "editor")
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
    get_project(db, project_id, user, "editor")
    ws = get_workspace(db, workspace_id, project_id, user, "editor")
    db.delete(ws)
    db.commit()
    return None


class _ProjectFileUpdate(BaseModel):
    name: str | None = None
    folder: str | None = None


def _project_file_row(db, project, file_id):
    pf.ensure_table(db)
    row = db.execute(
        select(pf.project_files).where(
            pf.project_files.c.id == file_id,
            pf.project_files.c.project_id == project.id,
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    mapping = row._mapping
    if project.organization_id is not None and mapping.get("organization_id") not in (None, project.organization_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    return row


@router.post("/{project_id}/files", status_code=status.HTTP_201_CREATED)
async def upload_project_file(
    project_id: int,
    file: UploadFile = File(...),
    folder: str | None = Form(default=None),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "editor")
    pf.ensure_table(db)

    max_bytes = int(os.getenv("PROJECT_FILE_MAX_BYTES", str(10 * 1024 * 1024)))
    # V4-010: stream with a running counter and abort at the cap instead of
    # buffering the entire upload before checking size.
    _buf = bytearray()
    while True:
        _chunk = await file.read(1024 * 1024)
        if not _chunk:
            break
        _buf.extend(_chunk)
        if len(_buf) > max_bytes:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="file too large")
    data = bytes(_buf)

    filename = file.filename or "file"
    # traversal validation
    try:
        safe_folder = pf.sanitize_folder(folder)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid folder")
    try:
        pf.validate_name(filename)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid name")

    ext = (filename.rsplit(".", 1)[-1].lower() if "." in filename else "")
    # V4-003: the extension allowlist is enforced independently of the
    # client-declared content-type (bad.exe + text/plain must not pass).
    # Extensionless uploads still require an exact text-like MIME type.
    if ext:
        if ext not in pf.ALLOWED_EXTENSIONS:
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="unsupported file type")
    elif not pf.is_text_like(file.content_type or "", ext):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="unsupported file type")
    # V4-004: never persist a raw client content-type for later serving.
    content_type = pf.sanitize_content_type(file.content_type or "application/octet-stream")

    org_id = project.organization_id
    if org_id is None:
        org_id = primary_org_id(db, user)

    storage_key = pf.build_storage_key(org_id, project.id, safe_folder, filename)
    try:
        get_storage().put(storage_key, data, content_type)
    except Exception:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="storage write failed")

    ingested, doc_id = pf.ingest_into_memory(db, project, user, filename, data, content_type)

    folder_value = safe_folder if safe_folder else None
    now = datetime.now(timezone.utc)
    result = db.execute(
        pf.project_files.insert().values(
            project_id=project.id,
            organization_id=org_id,
            uploaded_by=getattr(user, "id", None),
            folder=folder_value,
            name=filename,
            storage_key=storage_key,
            content_type=content_type,
            size=len(data),
            memory_ingested=bool(ingested),
            memory_document_id=doc_id,
            created_at=now,
        )
    )
    db.commit()
    file_id = result.inserted_primary_key[0]

    try:
        pf.record_version(db, file_id, project.id, storage_key, data)
    except Exception:
        pass

    row = db.execute(select(pf.project_files).where(pf.project_files.c.id == file_id)).first()
    body = pf.row_to_dict(row)
    body["memory_ingested"] = bool(ingested)
    body["version"] = pf.current_version(db, file_id)

    log_event(
        db,
        action="project_file.upload",
        org_id=org_id,
        actor_user_id=getattr(user, "id", None),
        resource_type="project_file",
        resource_id=file_id,
        metadata={"project_id": project.id, "name": filename},
    )
    return body


@router.get("/{project_id}/files")
def list_project_files(
    project_id: int,
    folder: str | None = Query(default=None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "viewer")
    pf.ensure_table(db)

    q = select(pf.project_files).where(pf.project_files.c.project_id == project.id)
    if project.organization_id is not None:
        q = q.where(pf.project_files.c.organization_id == project.organization_id)

    if folder is not None:
        try:
            safe_folder = pf.sanitize_folder(folder)
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid folder")
        folder_value = safe_folder if safe_folder else None
        q = q.where(pf.project_files.c.folder == folder_value)

    q = q.order_by(pf.project_files.c.created_at.desc(), pf.project_files.c.id.desc()).offset(offset).limit(limit)
    rows = db.execute(q).all()
    return [pf.row_to_dict(r) for r in rows]


@router.get("/{project_id}/files/{file_id}/download")
def download_project_file(
    project_id: int,
    file_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "viewer")
    pf.ensure_table(db)
    row = _project_file_row(db, project, file_id)
    m = row._mapping
    storage_key = m["storage_key"]
    try:
        data = get_storage().get(storage_key)
    except Exception:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File content not available")

    # V4-004/V4-011: never serve HTML/SVG inline, always nosniff, and build
    # Content-Disposition from a sanitized name (RFC 5987 for non-ASCII).
    content_type = pf.safe_serve_content_type(m["content_type"] or "application/octet-stream")
    name = (m["name"] or "file").replace('"', "").replace("\r", "").replace("\n", "")
    try:
        name.encode("ascii")
        disposition = f'attachment; filename="{name}"'
    except UnicodeEncodeError:
        from urllib.parse import quote

        disposition = f"attachment; filename*=UTF-8''{quote(name)}"
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/{project_id}/files/{file_id}")
def update_project_file(
    project_id: int,
    file_id: int,
    payload: _ProjectFileUpdate,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "editor")
    pf.ensure_table(db)
    row = _project_file_row(db, project, file_id)
    m = row._mapping

    current_folder = m["folder"] or ""
    current_name = m["name"]

    new_folder_input = payload.folder if payload.folder is not None else current_folder
    new_name_input = payload.name if payload.name is not None else current_name

    try:
        new_folder = pf.sanitize_folder(new_folder_input)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid folder")
    try:
        pf.validate_name(new_name_input)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid name")
    new_name = new_name_input

    folder_value = new_folder if new_folder else None

    # collision check
    collision = db.execute(
        select(pf.project_files).where(
            pf.project_files.c.project_id == project.id,
            pf.project_files.c.folder == folder_value,
            pf.project_files.c.name == new_name,
            pf.project_files.c.id != file_id,
        )
    ).first()
    if collision is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="name collision")

    # storage copy+delete if key changes
    old_key = m["storage_key"]
    org_id = m["organization_id"]
    if org_id is None:
        org_id = project.organization_id
    new_key = pf.build_storage_key(org_id, project.id, new_folder, new_name)
    content_type = m["content_type"] or "application/octet-stream"
    if new_key != old_key:
        try:
            data = get_storage().get(old_key)
        except Exception:
            data = None
        if data is None:
            # storage missing; still update metadata key? keep old_key to avoid broken link
            new_key = old_key
        else:
            try:
                get_storage().put(new_key, data, content_type)
                get_storage().delete(old_key)
            except Exception:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="storage update failed")

    db.execute(
        pf.project_files.update()
        .where(pf.project_files.c.id == file_id)
        .values(folder=folder_value, name=new_name, storage_key=new_key)
    )
    db.commit()

    updated = db.execute(select(pf.project_files).where(pf.project_files.c.id == file_id)).first()
    body = pf.row_to_dict(updated)

    log_event(
        db,
        action="project_file.rename",
        org_id=org_id,
        actor_user_id=getattr(user, "id", None),
        resource_type="project_file",
        resource_id=file_id,
        metadata={"project_id": project.id, "name": new_name, "folder": folder_value},
    )
    return body


@router.put("/{project_id}/files/{file_id}/content")
async def update_project_file_content(
    project_id: int,
    file_id: int,
    request: Request,
    file: UploadFile = File(...),
    expected_version: int | None = Form(default=None),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "editor")
    pf.ensure_table(db)
    row = _project_file_row(db, project, file_id)
    m = row._mapping

    if expected_version is None:
        hv = request.headers.get("If-Match-Version")
        if hv:
            try:
                expected_version = int(str(hv).strip().strip('\"'))
            except (TypeError, ValueError):
                expected_version = None

    max_bytes = int(os.getenv("PROJECT_FILE_MAX_BYTES", str(10 * 1024 * 1024)))
    _buf = bytearray()
    while True:
        _chunk = await file.read(1024 * 1024)
        if not _chunk:
            break
        _buf.extend(_chunk)
        if len(_buf) > max_bytes:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="file too large")
    data = bytes(_buf)

    content_type = pf.sanitize_content_type(file.content_type or "application/octet-stream")

    existing_folder = m.get("folder") or ""
    existing_name = m.get("name")

    try:
        body = pf.put_file_versioned(
            db,
            project=project,
            user=user,
            folder=existing_folder,
            name=existing_name,
            data=data,
            content_type=content_type,
            execution_id=None,
            expected_version=expected_version,
        )
    except pf.ConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"current_version": getattr(exc, "current_version", 0)},
        )
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid path")

    org_id = m.get("organization_id")
    if org_id is None:
        org_id = project.organization_id
    log_event(
        db,
        action="project_file.content_update",
        org_id=org_id,
        actor_user_id=getattr(user, "id", None),
        resource_type="project_file",
        resource_id=file_id,
        metadata={"project_id": project.id, "version": body.get("version")},
    )
    return body


@router.get("/{project_id}/files/{file_id}/versions")
def list_project_file_versions(
    project_id: int,
    file_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "viewer")
    pf.ensure_table(db)
    _project_file_row(db, project, file_id)

    rows = pf.list_versions(db, file_id)
    out = []
    for r in rows:
        mapping = getattr(r, "_mapping", None)
        if mapping is None:
            mapping = r
        created = mapping.get("created_at")
        if isinstance(created, datetime):
            created = created.isoformat()
        out.append(
            {
                "version": mapping.get("version"),
                "size": mapping.get("size"),
                "sha256": mapping.get("sha256"),
                "created_at": created,
                "execution_id": mapping.get("execution_id"),
                "note": mapping.get("note"),
            }
        )
    return out


class _RollbackBody(BaseModel):
    version: int


@router.post("/{project_id}/files/{file_id}/rollback")
def rollback_project_file(
    project_id: int,
    file_id: int,
    payload: _RollbackBody,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "editor")
    pf.ensure_table(db)
    row = _project_file_row(db, project, file_id)
    m = row._mapping

    target = None
    for r in pf.list_versions(db, file_id):
        mm = getattr(r, "_mapping", None)
        if mm is None:
            mm = r
        if mm.get("version") == payload.version:
            target = mm
            break
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="version not found")

    try:
        data = get_storage().get(target.get("storage_key"))
    except Exception:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="version content not available")

    content_type = m.get("content_type") or "application/octet-stream"
    existing_folder = m.get("folder") or ""
    existing_name = m.get("name")

    try:
        body = pf.put_file_versioned(
            db,
            project=project,
            user=user,
            folder=existing_folder,
            name=existing_name,
            data=data,
            content_type=content_type,
            execution_id=None,
            expected_version=None,
            note=f"rollback_of:{payload.version}",
        )
    except pf.ConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"current_version": getattr(exc, "current_version", 0)},
        )
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid path")

    org_id = m.get("organization_id")
    if org_id is None:
        org_id = project.organization_id
    log_event(
        db,
        action="project_file.rollback",
        org_id=org_id,
        actor_user_id=getattr(user, "id", None),
        resource_type="project_file",
        resource_id=file_id,
        metadata={"project_id": project.id, "version": payload.version},
    )
    return body


@router.delete("/{project_id}/files/{file_id}")
def delete_project_file(
    project_id: int,
    file_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = get_project(db, project_id, user, "editor")
    pf.ensure_table(db)
    row = _project_file_row(db, project, file_id)
    m = row._mapping

    storage_key = m["storage_key"]
    storage_missing = False
    try:
        get_storage().get(storage_key)
    except Exception:
        storage_missing = True
    try:
        get_storage().delete(storage_key)
    except Exception:
        pass

    doc_id = m.get("memory_document_id")
    if doc_id is not None:
        pf.delete_memory_document(db, project, doc_id)

    db.execute(pf.project_files.delete().where(pf.project_files.c.id == file_id))
    db.commit()

    org_id = m["organization_id"]
    if org_id is None:
        org_id = project.organization_id

    log_event(
        db,
        action="project_file.delete",
        org_id=org_id,
        actor_user_id=getattr(user, "id", None),
        resource_type="project_file",
        resource_id=file_id,
        metadata={"project_id": project.id},
    )

    response = {"id": file_id, "deleted": True}
    if storage_missing:
        response["note"] = "storage object missing"
    return response