from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings

from app.core.audit_hook import (
    ACTION_ENTITLEMENT,
    ACTION_LIMITS,
    audit_event,
)
from app.core.deps import (
    apply_tenant_scope,
    assert_org_access,
    csrf_protect,
    get_current_user,
    get_db,
    get_user_orgs,
    require_admin,
)
from app.core.security import redact_dict
from app.services.audit import redact_metadata
from app.models import AuditLog, Entitlement, Organization, Tier, UsageRecord, User
from app.services import flags as flags_service

from app.schemas.admin import (
    AuditEventRead,
    BenchmarkTriggerRequest,
    BenchmarkTriggerResponse,
    EntitlementRead,
    EntitlementUpdate,
    HealthRead,
    LimitsRead,
    LimitsUpdate,
    OrgUsageRead,
)


router = APIRouter(prefix="/admin", tags=["admin"])


def _get_entitlement(db, org_id=None, user_id=None):
    q = db.query(Entitlement)
    if org_id is not None:
        q = q.filter(Entitlement.organization_id == org_id)
    if user_id is not None:
        q = q.filter(Entitlement.user_id == user_id)
    return q.first()


def _assert_target_user(db, user, target_user_id: int | None, org_id: int | None) -> None:
    """Do not let a caller read/modify a user outside an org they belong to."""
    if target_user_id is None or int(target_user_id) == getattr(user, "id", None):
        return
    target = db.get(User, target_user_id)
    if target is None:
        return  # No existence leak; entitlement defaults apply.
    if org_id is not None and target.organization_id != org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
    if target.organization_id not in get_user_orgs(db, user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")


@router.get("/entitlements", response_model=EntitlementRead)
def get_entitlements(user=Depends(get_current_user), db: Session = Depends(get_db), organization_id: int | None = None, user_id: int | None = None):
    if organization_id is not None:
        assert_org_access(db, user, organization_id)
    org_id = organization_id or getattr(user, "organization_id", None)
    uid = user_id
    if uid is None and organization_id is None:
        uid = getattr(user, "id", None)
    _assert_target_user(db, user, uid, org_id)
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


@router.put("/entitlements", response_model=EntitlementRead, dependencies=[Depends(csrf_protect)])
def update_entitlements(payload: EntitlementUpdate, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    if payload.organization_id is not None:
        assert_org_access(db, user, payload.organization_id)
    org_id = payload.organization_id or getattr(user, "organization_id", None)
    uid = payload.user_id
    _assert_target_user(db, user, uid, org_id)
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
    audit_event(
        db, ACTION_ENTITLEMENT, user_id=getattr(user, "id", None),
        organization_id=org_id, details={"tier": payload.tier, "user_id": uid}, request=request,
    )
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
    if organization_id is not None:
        assert_org_access(db, user, organization_id)
    org_id = organization_id or getattr(user, "organization_id", None)
    uid = user_id if user_id is not None else getattr(user, "id", None)
    _assert_target_user(db, user, uid, org_id)
    ent = _get_entitlement(db, org_id, uid)
    limits = ent.limits if ent is not None and ent.limits else {}
    return LimitsRead(limits=limits)


@router.put("/limits", response_model=LimitsRead, dependencies=[Depends(csrf_protect)])
def update_limits(payload: LimitsUpdate, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    if payload.organization_id is not None:
        assert_org_access(db, user, payload.organization_id)
    org_id = payload.organization_id or getattr(user, "organization_id", None)
    uid = payload.user_id
    _assert_target_user(db, user, uid, org_id)
    ent = _get_entitlement(db, org_id, uid)
    if ent is None:
        ent = Entitlement(organization_id=org_id, user_id=uid, tier=Tier.BASIC, allowed_modes=["SINGLE"], limits=payload.limits)
        db.add(ent)
    else:
        ent.limits = payload.limits
    db.commit()
    audit_event(
        db, ACTION_LIMITS, user_id=getattr(user, "id", None),
        organization_id=org_id, details={"user_id": uid}, request=request,
    )
    return LimitsRead(limits=payload.limits)


@router.get("/health", response_model=HealthRead)
def admin_health(user=Depends(require_admin), db: Session = Depends(get_db)):
    try:
        db.execute(__import__("sqlalchemy").text("SELECT 1"))
        db_status = "ok"
    except Exception:
        db_status = "error"
    return HealthRead(status="ok", db=db_status)


@router.post("/benchmarks/trigger", response_model=BenchmarkTriggerResponse, dependencies=[Depends(csrf_protect)])
def trigger_benchmark(payload: BenchmarkTriggerRequest, user=Depends(require_admin), db: Session = Depends(get_db)):
    # stub: try to create benchmark run if services available
    try:
        from app.services.benchmarks import BenchmarkEngine  # type: ignore

        engine = BenchmarkEngine()
        run_id = engine.trigger(payload.suite_id, payload.model_id) if hasattr(engine, "trigger") else None
        return BenchmarkTriggerResponse(status="queued", run_id=run_id, message="Benchmark triggered")
    except Exception:
        return BenchmarkTriggerResponse(status="queued", run_id=None, message="Benchmark trigger stub (service unavailable)")


# ---------------------------------------------------------------------------
# Read endpoints (admin)
# ---------------------------------------------------------------------------
@router.get("/audit-events", response_model=list[AuditEventRead])
def list_audit_events(
    organization_id: int | None = Query(default=None),
    user_id: int | None = Query(default=None),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    if organization_id is not None:
        assert_org_access(db, user, organization_id)
    q = db.query(AuditLog)
    if organization_id is not None:
        q = q.filter(AuditLog.organization_id == organization_id)
    else:
        orgs = get_user_orgs(db, user)
        if orgs and not settings.ADMIN_CROSS_ORG_ACCESS:
            q = q.filter(AuditLog.organization_id.in_(orgs))
    if user_id is not None:
        q = q.filter(AuditLog.user_id == user_id)
    if action:
        q = q.filter(AuditLog.action == action)
    if resource_type:
        q = q.filter(AuditLog.resource_type == resource_type)
    rows = q.order_by(AuditLog.id.desc()).offset(offset).limit(limit).all()
    out = []
    for r in rows:
        out.append(
            AuditEventRead(
                id=r.id,
                organization_id=r.organization_id,
                user_id=r.user_id,
                action=r.action,
                resource_type=r.resource_type,
                resource_id=r.resource_id,
                details=redact_metadata(r.details) if r.details is not None else None,
                ip_address=r.ip_address,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
        )
    return out


@router.get("/benchmark-results")
def list_admin_benchmark_results(
    run_id: int | None = Query(default=None),
    include_mock: bool = Query(default=True),
    production_only: bool = Query(default=False),
    limit: int | None = Query(default=None),
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        from app.services.benchmarks import production_results
    except Exception:
        production_results = None

    exclude_mock = (not include_mock) or production_only
    if production_results is not None:
        rows = production_results(db, run_id=run_id, include_mock=not exclude_mock, limit=limit)
    else:
        from app.models import BenchmarkResult

        q = db.query(BenchmarkResult)
        if run_id is not None:
            q = q.filter(BenchmarkResult.run_id == run_id)
        rows = q.all()
        if limit is not None:
            rows = rows[: int(limit)]

    # tenant scoping via suite org
    try:
        from app.models import BenchmarkRun as BRun, BenchmarkSuite

        allowed_orgs = get_user_orgs(db, user)
        filtered = []
        for r in rows:
            run = db.get(BRun, r.run_id)
            suite = db.get(BenchmarkSuite, run.suite_id) if run is not None and run.suite_id is not None else None
            org_id = getattr(suite, "organization_id", None) if suite is not None else None
            if org_id is None or int(org_id) in (allowed_orgs or []):
                filtered.append(r)
        rows = filtered
    except Exception:
        pass

    out = []
    for r in rows:
        out.append(
            {
                "id": r.id,
                "run_id": r.run_id,
                "case_id": r.case_id,
                "score": r.score,
                "passed": r.passed,
                "latency_ms": r.latency_ms,
                "tokens_in": r.tokens_in,
                "tokens_out": r.tokens_out,
                "cost_estimate": float(r.cost_estimate) if r.cost_estimate is not None else None,
                "output": r.output,
                "error": r.error,
            }
        )
    if limit is not None:
        out = out[: int(limit)]
    return out


@router.get("/flags")
def get_flags(user=Depends(require_admin)):
    return flags_service.list_flags()


@router.put("/flags", dependencies=[Depends(csrf_protect)])
def update_flags(
    payload: dict[str, Any],
    request: Request,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    updates: dict[str, Any] = {}
    if isinstance(payload.get("flags"), dict):
        updates.update(payload["flags"])
    name = payload.get("name") or payload.get("key") or payload.get("flag")
    if name is not None:
        val = payload.get("enabled", payload.get("value", payload.get("is_enabled")))
        if val is None and name in payload:
            val = payload.get(name)
        if val is not None:
            updates[str(name)] = val
    if not updates:
        for key, val in payload.items():
            if key in {"name", "key", "flag", "enabled", "value", "is_enabled", "flags"}:
                continue
            if isinstance(val, bool):
                updates[str(key)] = val
    for key, val in updates.items():
        flags_service.set_flag(str(key), bool(val))
    try:
        from app.core.audit_hook import audit_event

        audit_event(
            db,
            "admin.flag_change",
            user_id=getattr(user, "id", None),
            organization_id=getattr(user, "organization_id", None),
            details={"flags": updates},
            request=request,
        )
    except Exception:
        pass
    return flags_service.list_flags()


@router.get("/orgs/{org_id}/usage", response_model=OrgUsageRead)
def get_org_usage(
    org_id: int,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    assert_org_access(db, user, org_id)

    entitlements = db.query(Entitlement).filter(Entitlement.organization_id == org_id).all()
    records = db.query(UsageRecord).filter(UsageRecord.organization_id == org_id).all()

    total_cost = 0.0
    has_cost = False
    input_tokens = 0
    output_tokens = 0
    cached_tokens = 0
    by_model: dict[Any, dict[str, Any]] = {}
    for r in records:
        if r.cost_estimate is not None:
            total_cost += float(r.cost_estimate)
            has_cost = True
        input_tokens += int(r.input_tokens or 0)
        output_tokens += int(r.output_tokens or 0)
        cached_tokens += int(r.cached_tokens or 0)
        mid = r.model_id
        bucket = by_model.setdefault(
            mid, {"model_id": mid, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "cost_usd": 0.0, "records": 0}
        )
        bucket["input_tokens"] += int(r.input_tokens or 0)
        bucket["output_tokens"] += int(r.output_tokens or 0)
        bucket["cached_tokens"] += int(r.cached_tokens or 0)
        if r.cost_estimate is not None:
            bucket["cost_usd"] += float(r.cost_estimate)
        bucket["records"] += 1

    caps: dict[str, Any] = {}
    for ent in entitlements:
        if ent.limits:
            caps.update(ent.limits or {})

    from app.schemas.admin import OrgUsageSpend

    spend = OrgUsageSpend(
        total_cost_usd=total_cost if has_cost else 0.0,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
        record_count=len(records),
    )

    return OrgUsageRead(
        organization_id=org_id,
        spend=spend,
        caps=caps,
        entitlements=[
            EntitlementRead(
                id=e.id,
                organization_id=e.organization_id,
                user_id=e.user_id,
                tier=str(getattr(e.tier, "value", e.tier)),
                allowed_modes=e.allowed_modes,
                limits=e.limits,
            )
            for e in entitlements
        ],
        usage_by_model=list(by_model.values()),
    )


@router.get("/orgs")
def list_orgs(user=Depends(require_admin), db: Session = Depends(get_db)):
    orgs = get_user_orgs(db, user)
    q = db.query(Organization)
    if orgs and not settings.ADMIN_CROSS_ORG_ACCESS:
        q = q.filter(Organization.id.in_(orgs))
    return [
        {"id": o.id, "name": o.name, "slug": o.slug, "is_active": o.is_active}
        for o in q.order_by(Organization.id).all()
    ]


@router.get("/users")
def list_users(
    organization_id: int | None = Query(default=None),
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    if organization_id is not None:
        assert_org_access(db, user, organization_id)
    q = db.query(User)
    if organization_id is not None:
        q = q.filter(User.organization_id == organization_id)
    else:
        orgs = get_user_orgs(db, user)
        if orgs and not settings.ADMIN_CROSS_ORG_ACCESS:
            q = q.filter(User.organization_id.in_(orgs))
    return [
        {
            "id": u.id,
            "email": u.email,
            "full_name": u.full_name,
            "is_active": u.is_active,
            "is_admin": u.is_admin,
            "organization_id": u.organization_id,
        }
        for u in q.order_by(User.id).all()
    ]


@router.get("/routing-policies")
def list_routing_policies(
    organization_id: int | None = Query(default=None),
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    from app.models import RoutingPolicy

    if organization_id is not None:
        assert_org_access(db, user, organization_id)
    q = db.query(RoutingPolicy)
    if organization_id is not None:
        q = q.filter(RoutingPolicy.organization_id == organization_id)
    else:
        orgs = get_user_orgs(db, user)
        if orgs and not settings.ADMIN_CROSS_ORG_ACCESS:
            q = q.filter(RoutingPolicy.organization_id.in_(orgs))
    out = []
    for p in q.order_by(RoutingPolicy.id).all():
        out.append(
            {
                "id": p.id,
                "organization_id": p.organization_id,
                "name": p.name,
                "profile": str(getattr(p.profile, "value", p.profile)),
                "weights": p.weights,
                "thresholds": p.thresholds,
                "is_default": p.is_default,
                "is_active": p.is_active,
            }
        )
    return out
