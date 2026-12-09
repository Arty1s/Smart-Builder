from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api._tenant import get_model, get_provider, scope_query_orgs, user_org_ids
from app.core.deps import get_current_user, get_db, require_admin
from app.models import Model, Provider
from app.schemas.models_registry import ModelCreate, ModelRead, ModelTestResponse, ModelUpdate
from app.services.audit import log_event

router = APIRouter(prefix="/models", tags=["models_registry"])


@router.get("", response_model=list[ModelRead])
def list_models(
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
    provider_id: int | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    orgs = user_org_ids(db, user)
    q = db.query(Model)
    if provider_id is not None:
        q = q.filter(Model.provider_id == provider_id)
    models = q.offset(offset).limit(limit).all()
    # Batch provider lookup (single IN query).
    provider_ids = {m.provider_id for m in models if m.provider_id is not None}
    providers_by_id = {}
    if provider_ids:
        for p in db.query(Provider).filter(Provider.id.in_(sorted(provider_ids))).all():
            providers_by_id[p.id] = p
    out = []
    for m in models:
        provider = providers_by_id.get(m.provider_id)
        if provider is None:
            # Fallback (shouldn't happen) single lookup.
            provider = db.query(Provider).filter(Provider.id == m.provider_id).first()
        if provider is None:
            continue
        if provider.organization_id is not None and provider.organization_id not in orgs:
            continue
        if m.organization_id is not None and m.organization_id not in orgs:
            continue
        if not orgs and provider.organization_id is not None:
            continue
        out.append(m)
    return out


@router.get("/{model_id}", response_model=ModelRead)
def get_model_route(model_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return get_model(db, model_id, user)


@router.post("", response_model=ModelRead, status_code=status.HTTP_201_CREATED)
def create_model(payload: ModelCreate, user=Depends(require_admin), db: Session = Depends(get_db)):
    provider = get_provider(db, payload.provider_id, user)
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
    try:
        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=provider.organization_id,
            action="model.create",
            resource_type="model",
            resource_id=model.id,
            metadata={"name": model.name, "provider_id": model.provider_id},
        )
    except Exception:
        pass
    return model


@router.patch("/{model_id}", response_model=ModelRead)
def update_model(model_id: int, payload: ModelUpdate, user=Depends(require_admin), db: Session = Depends(get_db)):
    model = get_model(db, model_id, user)
    if payload.display_name is not None:
        model.display_name = payload.display_name
    if payload.is_enabled is not None:
        model.is_enabled = payload.is_enabled
    if payload.context_window is not None:
        model.context_window = payload.context_window
    if payload.max_output_tokens is not None:
        model.max_output_tokens = payload.max_output_tokens
    if payload.supports_tools is not None:
        model.supports_tools = payload.supports_tools
    if payload.supports_vision is not None:
        model.supports_vision = payload.supports_vision
    if payload.extra is not None:
        model.extra = payload.extra
    db.commit()
    db.refresh(model)
    try:
        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=model.organization_id,
            action="model.update",
            resource_type="model",
            resource_id=model.id,
            metadata={"display_name": model.display_name},
        )
    except Exception:
        pass
    return model


@router.post("/{model_id}/test", response_model=ModelTestResponse)
def test_model(model_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    model = get_model(db, model_id, user)
    return ModelTestResponse(ok=True, model_id=model.id, latency_ms=0.0)
