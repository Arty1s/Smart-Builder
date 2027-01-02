"""Shared tenant-isolation helpers for API routers."""

from __future__ import annotations

import json
from typing import Any, Iterable

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import (
    Artifact,
    Conversation,
    Execution,
    OrganizationMember,
    Project,
    ProjectMember,
    Provider,
    Workspace,
    Model,
)


def user_org_ids(db: Session, user: Any) -> set[int]:
    ids: set[int] = set()
    uid = getattr(user, "id", None)
    if uid is not None:
        try:
            rows = db.query(OrganizationMember.organization_id).filter(
                OrganizationMember.user_id == uid
            ).all()
            for (oid,) in rows:
                if oid is not None:
                    ids.add(int(oid))
        except Exception:
            pass
    primary = getattr(user, "organization_id", None)
    if primary is not None:
        ids.add(int(primary))
    return ids


def primary_org_id(db: Session, user: Any) -> int | None:
    ids = user_org_ids(db, user)
    primary = getattr(user, "organization_id", None)
    if primary is not None and int(primary) in ids:
        return int(primary)
    if ids:
        return sorted(ids)[0]
    return None


def _not_found(detail: str = "Not found") -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _forbidden(detail: str = "Organization not accessible") -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def resolve_org_id(db: Session, user: Any, requested: int | None) -> int | None:
    orgs = user_org_ids(db, user)
    if requested is not None:
        if int(requested) not in orgs:
            raise _forbidden()
        return int(requested)
    return primary_org_id(db, user)


# What a project role allows. Every lookup below asks for "owner" unless the
# route says otherwise, so a route that forgets stays closed to collaborators.
ROLE_RANK = {"viewer": 1, "editor": 2, "owner": 3}


def project_role(db: Session, project: Project | None, user: Any) -> str | None:
    """"owner" for the organization the project belongs to, else the person's own role."""
    if project is None:
        return None
    if project.organization_id is not None and project.organization_id in user_org_ids(db, user):
        return "owner"
    row = (
        db.query(ProjectMember.role)
        .filter(ProjectMember.project_id == project.id, ProjectMember.user_id == getattr(user, "id", None))
        .first()
    )
    return row[0] if row and row[0] in ROLE_RANK else None


def member_project_ids(db: Session, user: Any) -> list[int]:
    """Projects other people have shared with this person."""
    rows = db.query(ProjectMember.project_id).filter(ProjectMember.user_id == getattr(user, "id", None))
    return [pid for (pid,) in rows]


def _require(role: str | None, need: str, missing: str) -> str:
    if role is None:
        raise _not_found(missing)
    if ROLE_RANK[role] < ROLE_RANK[need]:
        raise _forbidden(
            "Only the project's owner can do this" if need == "owner" else "You can view this project but not change it"
        )
    return role


def get_project(db: Session, project_id: int, user: Any, need: str = "owner") -> Project:
    obj = db.query(Project).filter(Project.id == project_id).first()
    _require(project_role(db, obj, user), need, "Project not found")
    return obj


def _shared_role(db: Session, project_id: int | None, user: Any) -> str | None:
    """The person's role in the project a chat or run belongs to."""
    if project_id is None:
        return None
    return project_role(db, db.query(Project).filter(Project.id == project_id).first(), user)


def get_conversation(db: Session, conv_id: int, user: Any, need: str = "owner") -> Conversation:
    obj = db.query(Conversation).filter(Conversation.id == conv_id).first()
    if obj is None:
        raise _not_found("Conversation not found")
    if obj.project_id is not None:
        role = _shared_role(db, obj.project_id, user)
        # An owner also has to own the chat itself, as before.
        if role == "owner" and obj.organization_id not in user_org_ids(db, user):
            role = None
        _require(role, need, "Conversation not found")
    elif obj.organization_id not in user_org_ids(db, user):
        raise _not_found("Conversation not found")
    return obj


def get_provider(db: Session, provider_id: int, user: Any) -> Provider:
    orgs = user_org_ids(db, user)
    q = db.query(Provider).filter(Provider.id == provider_id)
    if orgs:
        q = q.filter(Provider.organization_id.in_(sorted(orgs)))
    else:
        q = q.filter(False)
    obj = q.first()
    if not obj:
        raise _not_found("Provider not found")
    return obj


def get_model(db: Session, model_id: int, user: Any) -> Model:
    orgs = user_org_ids(db, user)
    model = db.query(Model).filter(Model.id == model_id).first()
    if not model:
        raise _not_found("Model not found")
    provider = db.query(Provider).filter(Provider.id == model.provider_id).first()
    if provider is None or provider.organization_id not in orgs:
        raise _not_found("Model not found")
    if model.organization_id is not None and model.organization_id not in orgs:
        raise _not_found("Model not found")
    return model


def get_execution(db: Session, exec_id: int, user: Any, need: str = "owner") -> Execution:
    obj = db.query(Execution).filter(Execution.id == exec_id).first()
    if not obj:
        raise _not_found("Execution not found")
    if obj.organization_id not in user_org_ids(db, user):
        # Not theirs: only a shared project can open it.
        _require(_shared_role(db, obj.project_id, user), need, "Execution not found")
    elif obj.project_id is not None and _shared_role(db, obj.project_id, user) != "owner":
        raise _not_found("Execution not found")
    if obj.conversation_id is not None:
        get_conversation_for_run(db, obj.conversation_id, user)
    return obj


def get_conversation_for_run(db: Session, conv_id: int, user: Any) -> None:
    try:
        get_conversation(db, conv_id, user, need="viewer")
    except HTTPException:
        raise _not_found("Execution not found") from None


def get_workspace(db: Session, workspace_id: int, project_id: int, user: Any, need: str = "owner") -> Workspace:
    project = get_project(db, project_id, user, need)
    ws = db.query(Workspace).filter(
        Workspace.id == workspace_id, Workspace.project_id == project_id
    ).first()
    if not ws:
        raise _not_found("Workspace not found")
    if ws.organization_id is not None and project.organization_id is not None and ws.organization_id != project.organization_id:
        raise _not_found("Workspace not found")
    return ws


def get_artifact(db: Session, artifact_id: int, user: Any, need: str = "owner") -> Artifact:
    orgs = user_org_ids(db, user)
    art = db.query(Artifact).filter(Artifact.id == artifact_id).first()
    if not art:
        raise _not_found("Artifact not found")
    if art.execution_id is not None:
        try:
            get_execution(db, art.execution_id, user, need)
        except HTTPException as exc:
            raise _not_found("Artifact not found") if exc.status_code == 404 else exc
        return art

    # Execution-less artifacts (e.g. project thumbnails) carry no execution row
    # to traverse, so ownership must be proven explicitly. Fail closed: if the
    # artifact has no tenant evidence, nobody but an admin may read it.
    extra = art.extra or {}
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except ValueError:
            extra = {}
    if not isinstance(extra, dict):
        extra = {}
    owner_org = extra.get("organization_id")
    if owner_org is not None and int(owner_org) in orgs:
        return art
    owner_project = extra.get("project_id")
    if owner_project is not None:
        proj = db.query(Project).filter(Project.id == int(owner_project)).first()
        role = project_role(db, proj, user)
        if role is not None:
            _require(role, need, "Artifact not found")
            return art
    if getattr(user, "is_admin", False):
        return art
    raise _not_found("Artifact not found")


def scope_query_orgs(query, model, orgs):
    org_list = list(orgs)
    if not hasattr(model, "organization_id"):
        return query
    if org_list:
        return query.filter(model.organization_id.in_(org_list))
    return query.filter(False)