from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.core.deps import apply_tenant_scope, get_current_user, get_db
from app.db import SessionLocal
from app.models import (
    Entitlement,
    Execution,
    ExecutionEvent,
    ExecutionStatus,
    ExecutionMode,
    OptimizationProfile,
    Tier,
)
from app.schemas.execution import (
    CancelResponse,
    ExecutionCreate,
    ExecutionEventRead,
    ExecutionRead,
)

router = APIRouter(prefix="/executions", tags=["executions"])

TERMINAL = {ExecutionStatus.COMPLETED, ExecutionStatus.FAILED, ExecutionStatus.CANCELLED}


def _enum_or_str(enum_cls, value):
    try:
        return enum_cls(value)
    except Exception:
        # try case-insensitive
        try:
            return enum_cls(str(value).upper())
        except Exception:
            return value


def _get_entitlement(db, user):
    org_id = getattr(user, "organization_id", None)
    user_id = getattr(user, "id", None)
    ent = None
    if org_id is not None:
        ent = db.query(Entitlement).filter(Entitlement.organization_id == org_id, Entitlement.user_id == user_id).first()
    if ent is None and org_id is not None:
        ent = db.query(Entitlement).filter(Entitlement.organization_id == org_id).first()
    if ent is None and user_id is not None:
        ent = db.query(Entitlement).filter(Entitlement.user_id == user_id).first()
    return ent


def _get_execution(db, exec_id, user):
    q = apply_tenant_scope(db.query(Execution).filter(Execution.id == exec_id), Execution, user)
    obj = q.first()
    if not obj:
        raise HTTPException(status_code=404, detail="Execution not found")
    return obj


def _enforce_entitlement(tier, mode):
    # Try billing service
    try:
        from app.services.billing import enforce as enforce_fn

        enforce_fn(tier, mode)
        return
    except ImportError:
        pass
    try:
        from app.services.billing import Entitlements

        Entitlements().enforce(tier, mode)
        return
    except Exception:
        pass
    # Fallback local
    allowed = {
        "BASIC": {"SINGLE"},
        "PRO": {"SINGLE", "SAME_MODEL_MULTI"},
        "ULTRA": {"SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"},
    }
    t = str(getattr(tier, "value", tier)).upper()
    m = str(getattr(mode, "value", mode)).upper()
    if m not in allowed.get(t, set()):
        raise HTTPException(status_code=403, detail=f"Tier {t} not entitled to mode {m}")


def _check_quota(user, db, budget):
    # budget validation
    if budget is not None and budget < 0:
        raise HTTPException(status_code=400, detail="Budget must be non-negative")
    # hook to usage service if available
    try:
        from app.services.usage import check_quota

        check_quota(user, getattr(user, "organization_id", None), budget)
        return
    except ImportError:
        pass
    try:
        from app.services.usage import UsageTracker

        tracker = UsageTracker()
        if hasattr(tracker, "check_quota"):
            tracker.check_quota(user, getattr(user, "organization_id", None), budget)
    except Exception:
        pass
    # rate limit stub
    from app.core.deps import check_rate_limit

    try:
        check_rate_limit(f"exec:{getattr(user, 'id', 'anon')}", limit=60)
    except HTTPException:
        raise


@router.post("", response_model=ExecutionRead, status_code=status.HTTP_201_CREATED)
def create_execution(payload: ExecutionCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    mode_enum = _enum_or_str(ExecutionMode, payload.mode)
    profile_enum = _enum_or_str(OptimizationProfile, payload.mode and payload.profile or payload.profile)
    try:
        profile_enum = _enum_or_str(OptimizationProfile, payload.profile)
    except Exception:
        profile_enum = payload.profile

    _check_quota(user, db, payload.budget)

    ent = _get_entitlement(db, user)
    tier = ent.tier if ent is not None else Tier.BASIC
    try:
        _enforce_entitlement(tier, mode_enum)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=403, detail=str(e))

    execution = Execution(
        organization_id=getattr(user, "organization_id", None),
        user_id=getattr(user, "id", None),
        project_id=payload.project_id,
        conversation_id=payload.conversation_id,
        status=ExecutionStatus.CREATED,
        mode=mode_enum,
        profile=profile_enum,
        prompt=payload.prompt,
        budget=payload.budget,
    )
    # Execution model has no routing_explanation column; store in? We'll attach via response only.
    db.add(execution)
    db.commit()
    db.refresh(execution)

    # Build response manually to include routing_explanation
    return ExecutionRead(
        id=execution.id,
        status=str(getattr(execution.status, "value", execution.status)),
        mode=str(getattr(execution.mode, "value", execution.mode)),
        profile=str(getattr(execution.profile, "value", execution.profile)),
        prompt=execution.prompt,
        budget=float(execution.budget) if execution.budget is not None else None,
        total_cost=float(execution.total_cost) if execution.total_cost is not None else None,
        error=execution.error,
        routing_explanation=execution.routing_explanation if hasattr(execution, "routing_explanation") else f"Mode {payload.mode} with profile {payload.profile}; routing pending.",
        project_id=execution.project_id,
        conversation_id=execution.conversation_id,
        organization_id=execution.organization_id,
        user_id=execution.user_id,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
    )


@router.get("", response_model=list[ExecutionRead])
def list_executions(user=Depends(get_current_user), db: Session = Depends(get_db)):
    q = apply_tenant_scope(db.query(Execution), Execution, user)
    rows = q.order_by(Execution.id.desc()).all()
    out = []
    for e in rows:
        out.append(
            ExecutionRead(
                id=e.id,
                status=str(getattr(e.status, "value", e.status)),
                mode=str(getattr(e.mode, "value", e.mode)),
                profile=str(getattr(e.profile, "value", e.profile)),
                prompt=e.prompt,
                budget=float(e.budget) if e.budget is not None else None,
                total_cost=float(e.total_cost) if e.total_cost is not None else None,
                error=e.error,
                routing_explanation=f"Mode {str(getattr(e.mode,'value',e.mode))} with profile {str(getattr(e.profile,'value',e.profile))}; routing pending.",
                project_id=e.project_id,
                conversation_id=e.conversation_id,
                organization_id=e.organization_id,
                user_id=e.user_id,
                created_at=e.created_at,
                updated_at=e.updated_at,
            )
        )
    return out


@router.get("/history", response_model=list[ExecutionRead])
def history(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return list_executions(user=user, db=db)


@router.get("/{execution_id}", response_model=ExecutionRead)
def get_execution(execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    e = _get_execution(db, execution_id, user)
    return ExecutionRead(
        id=e.id,
        status=str(getattr(e.status, "value", e.status)),
        mode=str(getattr(e.mode, "value", e.mode)),
        profile=str(getattr(e.profile, "value", e.profile)),
        prompt=e.prompt,
        budget=float(e.budget) if e.budget is not None else None,
        total_cost=float(e.total_cost) if e.total_cost is not None else None,
        error=e.error,
        routing_explanation=f"Mode {str(getattr(e.mode,'value',e.mode))} with profile {str(getattr(e.profile,'value',e.profile))}; routing pending.",
        project_id=e.project_id,
        conversation_id=e.conversation_id,
        organization_id=e.organization_id,
        user_id=e.user_id,
        created_at=e.created_at,
        updated_at=e.updated_at,
    )


@router.post("/{execution_id}/cancel", response_model=CancelResponse)
def cancel_execution(execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    e = _get_execution(db, execution_id, user)
    if str(getattr(e.status, "value", e.status)).upper() in {"COMPLETED", "FAILED", "CANCELLED"}:
        return CancelResponse(id=e.id, status=str(getattr(e.status, "value", e.status)), cancelled=False)
    e.status = ExecutionStatus.CANCELLED
    if not e.error:
        e.error = "Cancelled by user"
    # event
    seq = (db.query(func.max(ExecutionEvent.sequence)).filter(ExecutionEvent.execution_id == e.id).scalar() or 0) + 1
    db.add(ExecutionEvent(execution_id=e.id, event_type="cancelled", payload={"by": getattr(user, "id", None)}, sequence=seq))
    db.commit()
    db.refresh(e)
    return CancelResponse(id=e.id, status="CANCELLED", cancelled=True)


@router.get("/{execution_id}/events")
async def stream_events(execution_id: int, user=Depends(get_current_user)):
    # verify access
    with SessionLocal() as db:
        from app.core.deps import apply_tenant_scope

        q = apply_tenant_scope(db.query(Execution).filter(Execution.id == execution_id), Execution, user)
        ex = q.first()
        if not ex:
            raise HTTPException(status_code=404, detail="Execution not found")

    async def generator():
        last_seq = 0
        idle = 0
        yield {"event": "connected", "data": json.dumps({"execution_id": execution_id})}
        while True:
            with SessionLocal() as db:
                events = (
                    db.query(ExecutionEvent)
                    .filter(ExecutionEvent.execution_id == execution_id, ExecutionEvent.sequence > last_seq)
                    .order_by(ExecutionEvent.sequence.asc())
                    .all()
                )
                for ev in events:
                    last_seq = ev.sequence
                    payload = ev.payload or {}
                    yield {
                        "event": ev.event_type,
                        "data": json.dumps({"id": ev.id, "execution_id": ev.execution_id, "event_type": ev.event_type, "payload": payload, "sequence": ev.sequence}),
                    }
                ex = db.get(Execution, execution_id)
                status_val = str(getattr(ex.status, "value", ex.status)).upper() if ex else "UNKNOWN"
            if status_val in {"COMPLETED", "FAILED", "CANCELLED"}:
                yield {"event": "done", "data": json.dumps({"status": status_val})}
                break
            idle += 1
            if idle > 30:
                break
            await asyncio.sleep(1)

    return EventSourceResponse(generator())
