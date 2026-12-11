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


def get_project(db: Session, project_id: int, user: Any) -> Project:
    orgs = user_org_ids(db, user)
    q = db.query(Project).filter(Project.id == project_id)
    if orgs:
        q = q.filter(Project.organization_id.in_(sorted(orgs)))
    else:
        q = q.filter(False)
    obj = q.first()
    if not obj:
        raise _not_found("Project not found")
    return obj


def get_conversation(db: Session, conv_id: int, user: Any) -> Conversation:
    orgs = user_org_ids(db, user)
    q = db.query(Conversation).filter(Conversation.id == conv_id)
    if orgs:
        q = q.filter(Conversation.organization_id.in_(sorted(orgs)))
    else:
        q = q.filter(False)
    obj = q.first()
    if not obj:
        raise _not_found("Conversation not found")
    if obj.project_id is not None:
        proj = db.query(Project).filter(Project.id == obj.project_id).first()
        if proj is None or proj.organization_id not in orgs:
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


def get_execution(db: Session, exec_id: int, user: Any) -> Execution:
    orgs = user_org_ids(db, user)
    q = db.query(Execution).filter(Execution.id == exec_id)
    if orgs:
        q = q.filter(Execution.organization_id.in_(sorted(orgs)))
    else:
        q = q.filter(False)
    obj = q.first()
    if not obj:
        raise _not_found("Execution not found")
    if obj.project_id is not None:
        proj = db.query(Project).filter(Project.id == obj.project_id).first()
        if proj is None or proj.organization_id not in orgs:
            raise _not_found("Execution not found")
    if obj.conversation_id is not None:
        conv = db.query(Conversation).filter(Conversation.id == obj.conversation_id).first()
        if conv is None or conv.organization_id not in orgs:
            raise _not_found("Execution not found")
        if conv.project_id is not None:
            proj = db.query(Project).filter(Project.id == conv.project_id).first()
            if proj is None or proj.organization_id not in orgs:
                raise _not_found("Execution not found")
    return obj


def get_workspace(db: Session, workspace_id: int, project_id: int, user: Any) -> Workspace:
    project = get_project(db, project_id, user)
    orgs = user_org_ids(db, user)
    ws = db.query(Workspace).filter(
        Workspace.id == workspace_id, Workspace.project_id == project_id
    ).first()
    if not ws:
        raise _not_found("Workspace not found")
    if ws.organization_id is not None and ws.organization_id not in orgs:
        raise _not_found("Workspace not found")
    if ws.organization_id is not None and project.organization_id is not None and ws.organization_id != project.organization_id:
        raise _not_found("Workspace not found")
    return ws


def get_artifact(db: Session, artifact_id: int, user: Any) -> Artifact:
    orgs = user_org_ids(db, user)
    art = db.query(Artifact).filter(Artifact.id == artifact_id).first()
    if not art:
        raise _not_found("Artifact not found")
    if art.execution_id is not None:
        ex = db.query(Execution).filter(Execution.id == art.execution_id).first()
        if ex is None or ex.organization_id not in orgs:
            raise _not_found("Artifact not found")
        if ex.project_id is not None:
            proj = db.query(Project).filter(Project.id == ex.project_id).first()
            if proj is None or proj.organization_id not in orgs:
                raise _not_found("Artifact not found")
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
        if proj is not None and proj.organization_id in orgs:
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