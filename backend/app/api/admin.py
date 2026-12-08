from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import apply_tenant_scope, get_current_user, get_db, require_admin
from app.models import Entitlement, Tier, User
from app.schemas.admin import (
    BenchmarkTriggerRequest,
    BenchmarkTriggerResponse,
    EntitlementRead,
    EntitlementUpdate,
    HealthRead,
    LimitsRead,
    LimitsUpdate,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def _get_entitlement(db, org_id=None, user_id=None):
    q = db.query(Entitlement)
    if org_id is not None:
        q = q.filter(Entitlement.organization_id == org_id)
    if user_id is not None:
        q = q.filter(Entitlement.user_id == user_id)
    return q.first()


@router.get("/entitlements", response_model=EntitlementRead)
def get_entitlements(user=Depends(get_current_user), db: Session = Depends(get_db), organization_id: int | None = None, user_id: int | None = None):
    org_id = organization_id or getattr(user, "organization_id", None)
    uid = user_id
    if uid is None and organization_id is None:
        uid = getattr(user, "id", None)
    ent = _get_entitlement(db, org_id, uid)
    if ent is None:
        # default basic
        return EntitlementRead(organization_id=org_id, user_id=uid, tier="BASIC", allowed_modes=["SINGLE"], limits={})
    return EntitlementRead(
        id=ent.id,
        organization_id=ent.organization_id,
        user_id=ent.user_id,
        tier=str(getattr(ent.tier, "value", ent.tier)),
        allowed_modes=ent.allowed_modes,
        limits=ent.limits,
    )


@router.put("/entitlements", response_model=EntitlementRead)
def update_entitlements(payload: EntitlementUpdate, user=Depends(require_admin), db: Session = Depends(get_db)):
    org_id = payload.organization_id or getattr(user, "organization_id", None)
    uid = payload.user_id
    ent = _get_entitlement(db, org_id, uid)
    if ent is None:
        ent = Entitlement(organization_id=org_id, user_id=uid, tier=Tier.BASIC, allowed_modes=["SINGLE"], limits={})
        db.add(ent)
        db.flush()
    if payload.tier is not None:
        try:
            ent.tier = Tier(payload.tier.upper())
        except Exception:
            ent.tier = payload.tier
    if payload.allowed_modes is not None:
        ent.allowed_modes = payload.allowed_modes
    if payload.limits is not None:
        ent.limits = payload.limits
    db.commit()
    db.refresh(ent)
    return EntitlementRead(
        id=ent.id,
        organization_id=ent.organization_id,
        user_id=ent.user_id,
        tier=str(getattr(ent.tier, "value", ent.tier)),
        allowed_modes=ent.allowed_modes,
        limits=ent.limits,
    )


@router.get("/limits", response_model=LimitsRead)
def get_limits(user=Depends(get_current_user), db: Session = Depends(get_db), organization_id: int | None = None, user_id: int | None = None):
    org_id = organization_id or getattr(user, "organization_id", None)
    uid = user_id if user_id is not None else getattr(user, "id", None)
    ent = _get_entitlement(db, org_id, uid)
    limits = ent.limits if ent is not None and ent.limits else {}
    return LimitsRead(limits=limits)


@router.put("/limits", response_model=LimitsRead)
def update_limits(payload: LimitsUpdate, user=Depends(require_admin), db: Session = Depends(get_db)):
    org_id = payload.organization_id or getattr(user, "organization_id", None)
    uid = payload.user_id
    ent = _get_entitlement(db, org_id, uid)
    if ent is None:
        ent = Entitlement(organization_id=org_id, user_id=uid, tier=Tier.BASIC, allowed_modes=["SINGLE"], limits=payload.limits)
        db.add(ent)
    else:
        ent.limits = payload.limits
    db.commit()
    return LimitsRead(limits=payload.limits)


@router.get("/health", response_model=HealthRead)
def admin_health(user=Depends(require_admin), db: Session = Depends(get_db)):
    try:
        db.execute(__import__("sqlalchemy").text("SELECT 1"))
        db_status = "ok"
    except Exception:
        db_status = "error"
    return HealthRead(status="ok", db=db_status)


@router.post("/benchmarks/trigger", response_model=BenchmarkTriggerResponse)
def trigger_benchmark(payload: BenchmarkTriggerRequest, user=Depends(require_admin), db: Session = Depends(get_db)):
    # stub: try to create benchmark run if services available
    try:
        from app.services.benchmarks import BenchmarkEngine  # type: ignore

        engine = BenchmarkEngine()
        run_id = engine.trigger(payload.suite_id, payload.model_id) if hasattr(engine, "trigger") else None
        return BenchmarkTriggerResponse(status="queued", run_id=run_id, message="Benchmark triggered")
    except Exception:
        return BenchmarkTriggerResponse(status="queued", run_id=None, message="Benchmark trigger stub (service unavailable)")
