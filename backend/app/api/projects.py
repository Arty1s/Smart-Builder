from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import apply_tenant_scope, get_current_user, get_db
from app.models import Project, Workspace
from app.schemas.project import (
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    WorkspaceCreate,
    WorkspaceRead,
    WorkspaceUpdate,
)

router = APIRouter(prefix="/projects", tags=["projects"])


def _get_project(db, project_id, user):
    q = db.query(Project).filter(Project.id == project_id)
    q = apply_tenant_scope(q, Project, user)
    obj = q.first()
    if not obj:
        raise HTTPException(status_code=404, detail="Project not found")
    return obj


@router.get("", response_model=list[ProjectRead])
def list_projects(user=Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Project)
    q = apply_tenant_scope(q, Project, user)
    return q.order_by(Project.id.desc()).all()


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = payload.organization_id or getattr(user, "organization_id", None)
    project = Project(
        name=payload.name,
        description=payload.description,
        organization_id=org_id,
        user_id=getattr(user, "id", None),
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_project(db, project_id, user)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(project_id: int, payload: ProjectUpdate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = _get_project(db, project_id, user)
    if payload.name is not None:
        project.name = payload.name
    if payload.description is not None:
        project.description = payload.description
    db.commit()
    db.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = _get_project(db, project_id, user)
    db.delete(project)
    db.commit()
    return None


@router.get("/{project_id}/workspaces", response_model=list[WorkspaceRead])
def list_workspaces(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _get_project(db, project_id, user)
    q = db.query(Workspace).filter(Workspace.project_id == project_id)
    q = apply_tenant_scope(q, Workspace, user)
    return q.all()


@router.post("/{project_id}/workspaces", response_model=WorkspaceRead, status_code=status.HTTP_201_CREATED)
def create_workspace(project_id: int, payload: WorkspaceCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _get_project(db, project_id, user)
    org_id = getattr(user, "organization_id", None)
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
    _get_project(db, project_id, user)
    ws = db.query(Workspace).filter(Workspace.id == workspace_id, Workspace.project_id == project_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    ws = apply_tenant_scope(db.query(Workspace).filter(Workspace.id == workspace_id), Workspace, user).first() or ws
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
    _get_project(db, project_id, user)
    ws = apply_tenant_scope(db.query(Workspace).filter(Workspace.id == workspace_id, Workspace.project_id == project_id), Workspace, user).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    db.delete(ws)
    db.commit()
    return None
