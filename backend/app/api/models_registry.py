from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import apply_tenant_scope, get_current_user, get_db, require_admin
from app.models import Model, Provider
from app.schemas.models_registry import ModelCreate, ModelRead, ModelTestResponse

router = APIRouter(prefix="/models", tags=["models_registry"])


def _get_model(db, model_id, user):
    q = db.query(Model).filter(Model.id == model_id)
    # tenant scope via provider/org
    obj = q.first()
    if not obj:
        raise HTTPException(status_code=404, detail="Model not found")
    # scope
    provider = db.query(Provider).filter(Provider.id == obj.provider_id).first()
    if provider is not None:
        scoped = apply_tenant_scope(db.query(Provider).filter(Provider.id == provider.id), Provider, user).first()
        if not scoped:
            raise HTTPException(status_code=404, detail="Model not found")
    return obj


@router.get("", response_model=list[ModelRead])
def list_models(user=Depends(get_current_user), db: Session = Depends(get_db), provider_id: int | None = None):
    q = db.query(Model)
    if provider_id is not None:
        q = q.filter(Model.provider_id == provider_id)
    # tenant scope via providers
    models = q.all()
    out = []
    for m in models:
        provider = db.query(Provider).filter(Provider.id == m.provider_id).first()
        if provider is None:
            continue
        scoped = apply_tenant_scope(db.query(Provider).filter(Provider.id == provider.id), Provider, user).first()
        if not scoped:
            continue
        out.append(m)
    return out


@router.get("/{model_id}", response_model=ModelRead)
def get_model(model_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_model(db, model_id, user)


@router.post("", response_model=ModelRead, status_code=status.HTTP_201_CREATED)
def create_model(payload: ModelCreate, user=Depends(require_admin), db: Session = Depends(get_db)):
    provider = db.query(Provider).filter(Provider.id == payload.provider_id).first()
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    scoped = apply_tenant_scope(db.query(Provider).filter(Provider.id == provider.id), Provider, user).first()
    if not scoped:
        raise HTTPException(status_code=404, detail="Provider not found")
    model = Model(
        provider_id=payload.provider_id,
        organization_id=provider.organization_id,
        name=payload.name,
        display_name=payload.display_name,
        is_enabled=payload.is_enabled,
        context_window=payload.context_window,
        max_output_tokens=payload.max_output_tokens,
        supports_tools=payload.supports_tools,
        supports_vision=payload.supports_vision,
        extra=payload.extra,
    )
    db.add(model)
    db.commit()
    db.refresh(model)
    return model


@router.post("/{model_id}/test", response_model=ModelTestResponse)
def test_model(model_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    model = _get_model(db, model_id, user)
    return ModelTestResponse(ok=True, model_id=model.id, latency_ms=0.0)
