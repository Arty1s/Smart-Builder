from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import apply_tenant_scope, get_current_user, get_db, require_admin
from app.core.security import encrypt_credentials, redact_dict
from app.models import Model, Provider, ProviderCredential
from app.schemas.provider import (
    ProviderCreate,
    ProviderRead,
    ProviderTestResponse,
    ProviderUpdate,
)

router = APIRouter(prefix="/providers", tags=["providers"])


def _get_provider(db, provider_id, user):
    q = apply_tenant_scope(db.query(Provider).filter(Provider.id == provider_id), Provider, user)
    obj = q.first()
    if not obj:
        raise HTTPException(status_code=404, detail="Provider not found")
    return obj


@router.get("", response_model=list[ProviderRead])
def list_providers(user=Depends(get_current_user), db: Session = Depends(get_db)):
    q = apply_tenant_scope(db.query(Provider), Provider, user)
    return q.order_by(Provider.id.desc()).all()


@router.post("", response_model=ProviderRead, status_code=status.HTTP_201_CREATED)
def create_provider(payload: ProviderCreate, user=Depends(require_admin), db: Session = Depends(get_db)):
    org_id = payload.organization_id or getattr(user, "organization_id", None)
    provider = Provider(
        name=payload.name,
        kind=payload.kind,
        base_url=payload.base_url,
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
    return provider


@router.get("/{provider_id}", response_model=ProviderRead)
def get_provider(provider_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_provider(db, provider_id, user)


@router.patch("/{provider_id}", response_model=ProviderRead)
def update_provider(provider_id: int, payload: ProviderUpdate, user=Depends(require_admin), db: Session = Depends(get_db)):
    provider = _get_provider(db, provider_id, user)
    if payload.name is not None:
        provider.name = payload.name
    if payload.kind is not None:
        provider.kind = payload.kind
    if payload.base_url is not None:
        provider.base_url = payload.base_url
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
    return provider


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    provider = _get_provider(db, provider_id, user)
    db.delete(provider)
    db.commit()
    return None


@router.post("/{provider_id}/test", response_model=ProviderTestResponse)
def test_provider(provider_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    provider = _get_provider(db, provider_id, user)
    # Try to use provider gateway if available
    try:
        from app.services.providers.gateway import ProviderGateway  # type: ignore
    except Exception:
        ProviderGateway = None
    models_count = db.query(Model).filter(Model.provider_id == provider.id).count()
    if provider.is_mock:
        return ProviderTestResponse(healthy=True, models_count=models_count, is_mock=True)
    # connectivity stub
    healthy = bool(provider.is_enabled and provider.is_healthy)
    return ProviderTestResponse(healthy=healthy, models_count=models_count, is_mock=provider.is_mock, error=None if healthy else "unhealthy")
