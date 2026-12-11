"""Session-authenticated API key management.

These endpoints are for the dashboard, not external callers: they require the
normal login session (cookie or Bearer) and never appear under ``/api/v1``.
The raw secret is returned only in the create/rotate response.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.audit_hook import audit_event
from app.core.deps import get_current_user, get_db
from app.schemas.auth import ApiKeyCreated, ApiKeyCreate, ApiKeyPublic
from app.services import api_keys as key_service

router = APIRouter(prefix="/keys", tags=["api-keys"])


def _owner(user, db) -> tuple[int, int]:
    """Resolve (organization_id, user_id) strictly from the session identity."""
    organization_id = getattr(user, "organization_id", None)
    user_id = getattr(user, "id", None)
    if user_id is None or organization_id is None:
        raise HTTPException(status_code=403, detail="Account has no organization")
    return int(organization_id), int(user_id)


@router.post("", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
def create_key(
    payload: ApiKeyCreate,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    org_id, user_id = _owner(user, db)
    issued = key_service.create_key(
        db,
        organization_id=org_id,
        user_id=user_id,
        name=payload.name,
        scopes=payload.scopes,
    )
    audit_event(
        db,
        "api_key.create",
        user_id=user_id,
        organization_id=org_id,
        resource_type="api_key",
        resource_id=str(issued.record.id),
        details={"name": payload.name, "scopes": list(issued.record.scopes)},
    )
    data = issued.record.public()
    data["secret"] = issued.secret
    return ApiKeyCreated(**data)


@router.get("", response_model=list[ApiKeyPublic])
def list_keys(user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id, user_id = _owner(user, db)
    # Never include key_hash (or a secret) in list responses.
    return [ApiKeyPublic(**item) for item in key_service.list_public(db, organization_id=org_id, user_id=user_id)]


@router.post("/{key_id}/rotate", response_model=ApiKeyCreated)
def rotate_key(
    key_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    org_id, user_id = _owner(user, db)
    issued = key_service.rotate_key(db, key_id, organization_id=org_id, user_id=user_id)
    if issued is None:
        raise HTTPException(status_code=404, detail="API key not found")
    audit_event(
        db,
        "api_key.rotate",
        user_id=user_id,
        organization_id=org_id,
        resource_type="api_key",
        resource_id=str(key_id),
        details={"name": issued.record.name},
    )
    data = issued.record.public()
    data["secret"] = issued.secret
    return ApiKeyCreated(**data)


@router.delete("/{key_id}")
def delete_key(
    key_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    org_id, user_id = _owner(user, db)
    if not key_service.revoke_key(db, key_id, organization_id=org_id, user_id=user_id):
        raise HTTPException(status_code=404, detail="API key not found")
    audit_event(
        db,
        "api_key.revoke",
        user_id=user_id,
        organization_id=org_id,
        resource_type="api_key",
        resource_id=str(key_id),
    )
    return {"status": "ok", "revoked": True}
