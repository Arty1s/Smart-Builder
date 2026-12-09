from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api._tenant import get_provider, resolve_org_id, scope_query_orgs, user_org_ids
from app.core.config import settings
from app.core.deps import apply_tenant_scope, get_current_user, get_db, require_admin
from app.core.security import encrypt_credentials, redact_dict
from app.models import Model, Provider, ProviderCredential
from app.schemas.provider import (
    ProviderCreate,
    ProviderRead,
    ProviderTestResponse,
    ProviderUpdate,
)
from app.services.audit import AuditAction, log_event
from app.services.providers.openai_compatible import validate_base_url

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=list[ProviderRead])
def list_providers(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    orgs = user_org_ids(db, user)
    q = db.query(Provider)
    q = scope_query_orgs(q, Provider, orgs)
    return q.order_by(Provider.id.desc()).offset(offset).limit(limit).all()


def _validate_provider_base_url(value):
    if value is None:
        return None
    try:
        return validate_base_url(value, allow_private_hosts=settings.ALLOW_PRIVATE_PROVIDERS)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid base_url: {exc}")


@router.post("", response_model=ProviderRead, status_code=status.HTTP_201_CREATED)
def create_provider(payload: ProviderCreate, user=Depends(require_admin), db: Session = Depends(get_db)):
    org_id = resolve_org_id(db, user, payload.organization_id)
    base_url = _validate_provider_base_url(payload.base_url)
    provider = Provider(
        name=payload.name,
        kind=payload.kind,
        base_url=base_url,
        is_enabled=payload.is_enabled,
        is_healthy=payload.is_healthy,
        is_mock=payload.is_mock,
        extra=payload.extra,
        organization_id=org_id,
    )
    db.add(provider)
    db.flush()

    if payload.api_key:
        cred = ProviderCredential(
            provider_id=provider.id,
            organization_id=org_id,
            encrypted_blob=encrypt_credentials({"api_key": payload.api_key}),
            key_version="v1",
        )
        db.add(cred)

    db.commit()
    db.refresh(provider)
    try:
        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=org_id,
            action=AuditAction.PROVIDER_CREATE,
            resource_type="provider",
            resource_id=provider.id,
            metadata={"name": provider.name, "kind": provider.kind},
        )
    except Exception:
        pass
    return provider


@router.get("/{provider_id}", response_model=ProviderRead)
def get_provider_route(provider_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return get_provider(db, provider_id, user)


@router.patch("/{provider_id}", response_model=ProviderRead)
def update_provider(provider_id: int, payload: ProviderUpdate, user=Depends(require_admin), db: Session = Depends(get_db)):
    provider = get_provider(db, provider_id, user)
    if payload.name is not None:
        provider.name = payload.name
    if payload.kind is not None:
        provider.kind = payload.kind
    if payload.base_url is not None:
        provider.base_url = _validate_provider_base_url(payload.base_url)
    if payload.is_enabled is not None:
        provider.is_enabled = payload.is_enabled
    if payload.is_healthy is not None:
        provider.is_healthy = payload.is_healthy
    if payload.extra is not None:
        provider.extra = payload.extra
    if payload.api_key:
        cred = db.query(ProviderCredential).filter(ProviderCredential.provider_id == provider.id).first()
        blob = encrypt_credentials({"api_key": payload.api_key})
        if cred:
            cred.encrypted_blob = blob
        else:
            db.add(ProviderCredential(provider_id=provider.id, organization_id=provider.organization_id, encrypted_blob=blob, key_version="v1"))
    db.commit()
    db.refresh(provider)
    try:
        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=provider.organization_id,
            action=AuditAction.PROVIDER_UPDATE,
            resource_type="provider",
            resource_id=provider.id,
            metadata={"name": provider.name},
        )
    except Exception:
        pass
    return provider


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    provider = get_provider(db, provider_id, user)
    pid = provider.id
    org_id = provider.organization_id
    name = provider.name
    db.delete(provider)
    db.commit()
    try:
        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=org_id,
            action=AuditAction.PROVIDER_DELETE,
            resource_type="provider",
            resource_id=pid,
            metadata={"name": name},
        )
    except Exception:
        pass
    return None


@router.post("/{provider_id}/test", response_model=ProviderTestResponse)
def test_provider(provider_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    provider = get_provider(db, provider_id, user)
    try:
        from app.services.providers.gateway import ProviderGateway  # type: ignore
    except Exception:
        ProviderGateway = None
    models_count = db.query(Model).filter(Model.provider_id == provider.id).count()
    if provider.is_mock:
        return ProviderTestResponse(healthy=True, models_count=models_count, is_mock=True)
    healthy = bool(provider.is_enabled and provider.is_healthy)
    return ProviderTestResponse(healthy=healthy, models_count=models_count, is_mock=provider.is_mock, error=None if healthy else "unhealthy")
