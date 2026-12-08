from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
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


@router.get("", response_model=list[ProjectRead])
def list_projects(user=Depends(get_current_user), db: Session = Depends(get_db)):
    orgs = user_org_ids(db, user)
    q = db.query(Project)
    q = scope_query_orgs(q, Project, orgs)
    return q.order_by(Project.id.desc()).all()


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = resolve_org_id(db, user, payload.organization_id)
    project = Project(
        name=payload.name,
        description=payload.description,
        instructions=payload.instructions,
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
    db.commit()
    db.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_project(db, project_id, user)
    db.delete(project)
    db.commit()
    return None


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
