from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import HttpUrl
from sqlalchemy.orm import Session

from app.api._tenant import get_execution as get_tenant_execution, primary_org_id, user_org_ids
from app.core.deps import apply_tenant_scope, get_current_user, get_db, require_admin
from app.models import (
    CompetitorPrice,
    CompetitorPriceHistory,
    CompetitorSubscription,
    EfficiencyReport,
    Execution,
    ExecutionStatus,
    MonthlyReport,
    UsageRecord,
)
from app.schemas.cost_intelligence import (
    CompetitorPriceCreate,
    CompetitorPriceHistoryRead,
    CompetitorPriceRead,
    CompetitorPriceUpdate,
    CompetitorSubscriptionCreate,
    CompetitorSubscriptionRead,
    CompetitorSubscriptionUpdate,
    EfficiencyReportRead,
    MonthlyReportRead,
)

router = APIRouter(tags=["cost-intelligence"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _get_execution(db: Session, exec_id: int, user: Any) -> Execution:
    return get_tenant_execution(db, exec_id, user)


def _to_str_url(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _price_snapshot(row: Any) -> dict[str, Any]:
    """Build a full snapshot dict from a CompetitorPrice row or dict."""
    if isinstance(row, dict):
        data = {}
        for k, v in row.items():
            if isinstance(v, datetime):
                v = v.isoformat()
            try:
                from decimal import Decimal

                if isinstance(v, Decimal):
                    v = float(v)
            except Exception:
                pass
            data[k] = v
    else:
        data = {}
        for field in (
            "id",
            "competitor",
            "model_match",
            "input_per_1m_usd",
            "output_per_1m_usd",
            "cache_read_per_1m_usd",
            "reasoning_pricing_note",
            "source_url",
            "verification_date",
            "confidence",
            "is_current",
            "notes",
        ):
            val = getattr(row, field, None)
            if isinstance(val, HttpUrl):
                val = str(val)
            if isinstance(val, datetime):
                val = val.isoformat()
            try:
                from decimal import Decimal

                if isinstance(val, Decimal):
                    val = float(val)
            except Exception:
                pass
            data[field] = val
    # normalise price_id
    if "price_id" not in data and "id" in data:
        data["price_id"] = data.get("id")
    return data


def record_price_history(db: Session, price_row_snapshot: Any, change_source: str = "api") -> CompetitorPriceHistory:
    """Auto-write a history row for a competitor price snapshot.

    Accepts either a ``CompetitorPrice`` ORM instance or a dict snapshot.
    """
    snap = _price_snapshot(price_row_snapshot)
    price_id = snap.get("price_id") or snap.get("id")
    if price_id is None:
        raise HTTPException(status_code=400, detail="price_id required for history")
    # coerce verification_date
    vdate = snap.get("verification_date")
    if isinstance(vdate, str):
        try:
            vdate = datetime.fromisoformat(vdate.replace("Z", "+00:00"))
        except Exception:
            vdate = None
    history = CompetitorPriceHistory(
        price_id=int(price_id),
        competitor=snap.get("competitor"),
        model_match=snap.get("model_match"),
        input_per_1m_usd=snap.get("input_per_1m_usd"),
        output_per_1m_usd=snap.get("output_per_1m_usd"),
        cache_read_per_1m_usd=snap.get("cache_read_per_1m_usd"),
        reasoning_pricing_note=snap.get("reasoning_pricing_note"),
        source_url=snap.get("source_url"),
        verification_date=vdate,
        confidence=snap.get("confidence"),
        is_current=snap.get("is_current"),
        snapshot=snap,
        changed_at=datetime.now(timezone.utc),
        change_source=change_source,
    )
    db.add(history)
    db.flush()
    return history


RATE_FIELDS = {
    "input_per_1m_usd",
    "output_per_1m_usd",
    "cache_read_per_1m_usd",
    "reasoning_pricing_note",
}


def _get_price(db: Session, price_id: int) -> CompetitorPrice:
    row = db.get(CompetitorPrice, price_id)
    if not row:
        raise HTTPException(status_code=404, detail="Competitor price not found")
    return row


def _get_subscription(db: Session, sub_id: int) -> CompetitorSubscription:
    row = db.get(CompetitorSubscription, sub_id)
    if not row:
        raise HTTPException(status_code=404, detail="Competitor subscription not found")
    return row


# ---------------------------------------------------------------------------
# Admin CRUD: competitor prices
# ---------------------------------------------------------------------------
@router.get("/admin/competitor-prices", response_model=list[CompetitorPriceRead])
def list_competitor_prices(user=Depends(require_admin), db: Session = Depends(get_db)):
    return db.query(CompetitorPrice).order_by(CompetitorPrice.id.asc()).all()


@router.post(
    "/admin/competitor-prices",
    response_model=CompetitorPriceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_competitor_price(
    payload: CompetitorPriceCreate,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = CompetitorPrice(
        competitor=payload.competitor.value if hasattr(payload.competitor, "value") else str(payload.competitor),
        model_match=payload.model_match,
        input_per_1m_usd=payload.input_per_1m_usd,
        output_per_1m_usd=payload.output_per_1m_usd,
        cache_read_per_1m_usd=payload.cache_read_per_1m_usd,
        reasoning_pricing_note=payload.reasoning_pricing_note,
        source_url=_to_str_url(payload.source_url),
        verification_date=payload.verification_date,
        confidence=payload.confidence.value if hasattr(payload.confidence, "value") else str(payload.confidence),
        is_current=payload.is_current,
        notes=payload.notes,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.get("/admin/competitor-prices/{price_id}", response_model=CompetitorPriceRead)
def get_competitor_price(price_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    return _get_price(db, price_id)


@router.put("/admin/competitor-prices/{price_id}", response_model=CompetitorPriceRead)
def update_competitor_price(
    price_id: int,
    payload: CompetitorPriceUpdate,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = _get_price(db, price_id)
    data = payload.model_dump(exclude_unset=True)

    # detect rate changes BEFORE applying
    rate_changed = False
    for field in RATE_FIELDS:
        if field in data:
            old_val = getattr(row, field, None)
            new_val = data[field]
            if old_val != new_val:
                rate_changed = True
                break
    # also treat source/verification/confidence changes? contract: rates only. keep rates.

    if rate_changed:
        record_price_history(db, _price_snapshot(row), change_source="update")

    # apply updates
    for key, value in data.items():
        if key == "source_url":
            value = _to_str_url(value)
        elif key in ("competitor", "confidence"):
            value = value.value if hasattr(value, "value") else value
        setattr(row, key, value)

    db.commit()
    db.refresh(row)
    return row


@router.delete("/admin/competitor-prices/{price_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_competitor_price(price_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    row = _get_price(db, price_id)
    db.delete(row)
    db.commit()
    return None


# ---------------------------------------------------------------------------
# Admin CRUD: competitor subscriptions
# ---------------------------------------------------------------------------
@router.get("/admin/competitor-subscriptions", response_model=list[CompetitorSubscriptionRead])
def list_competitor_subscriptions(user=Depends(require_admin), db: Session = Depends(get_db)):
    return db.query(CompetitorSubscription).order_by(CompetitorSubscription.id.asc()).all()


@router.post(
    "/admin/competitor-subscriptions",
    response_model=CompetitorSubscriptionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_competitor_subscription(
    payload: CompetitorSubscriptionCreate,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = CompetitorSubscription(
        competitor=payload.competitor.value if hasattr(payload.competitor, "value") else str(payload.competitor),
        plan_name=payload.plan_name,
        price_monthly_usd=payload.price_monthly_usd,
        usage_limit_desc=payload.usage_limit_desc,
        limit_window=payload.limit_window,
        allowance_model=payload.allowance_model.value if hasattr(payload.allowance_model, "value") else str(payload.allowance_model),
        source_url=_to_str_url(payload.source_url),
        verification_date=payload.verification_date,
        evidence=payload.evidence.value if hasattr(payload.evidence, "value") else str(payload.evidence),
        notes=payload.notes,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.get("/admin/competitor-subscriptions/{sub_id}", response_model=CompetitorSubscriptionRead)
def get_competitor_subscription(sub_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    return _get_subscription(db, sub_id)


@router.put("/admin/competitor-subscriptions/{sub_id}", response_model=CompetitorSubscriptionRead)
def update_competitor_subscription(
    sub_id: int,
    payload: CompetitorSubscriptionUpdate,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = _get_subscription(db, sub_id)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        if key == "source_url":
            value = _to_str_url(value)
        elif key in ("competitor", "allowance_model", "evidence"):
            value = value.value if hasattr(value, "value") else value
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/admin/competitor-subscriptions/{sub_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_competitor_subscription(sub_id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    row = _get_subscription(db, sub_id)
    db.delete(row)
    db.commit()
    return None


# ---------------------------------------------------------------------------
# Efficiency reports
# ---------------------------------------------------------------------------
def _build_efficiency_report(execution_id: int, user: Any, db: Session) -> EfficiencyReport:
    exec_obj = _get_execution(db, execution_id, user)

    # Import intelligence service inside function (may be unavailable).
    try:
        from app.services.intelligence import report_builder, counterfactual  # noqa: F401
    except Exception as exc:
        raise HTTPException(
            status_code=501,
            detail=f"Cost intelligence service unavailable: {exc}",
        )

    # Read usage from usage_records.
    usage_rows = (
        db.query(UsageRecord).filter(UsageRecord.execution_id == execution_id).all()
    )

    # Aggregate usage totals.
    input_tokens = sum(getattr(r, "input_tokens", 0) or 0 for r in usage_rows)
    output_tokens = sum(getattr(r, "output_tokens", 0) or 0 for r in usage_rows)
    cached_tokens = sum(getattr(r, "cached_tokens", 0) or 0 for r in usage_rows)
    actual_cost = exec_obj.total_cost
    if actual_cost is None:
        costs = [r.cost_estimate for r in usage_rows if r.cost_estimate is not None]
        actual_cost = sum(costs) if costs else None

    duration_s = None
    if exec_obj.started_at and exec_obj.finished_at:
        duration_s = (exec_obj.finished_at - exec_obj.started_at).total_seconds()

    # Build usage breakdown if service provides the class.
    usage_obj: Any = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
        "reasoning_tokens": 0,
        "tool_calls": 0,
        "retries": 0,
        "agent_overhead_factor": 1.0,
        "duration_s": duration_s or 0.0,
    }
    UB = getattr(counterfactual, "UsageBreakdown", None)
    if UB is not None:
        try:
            usage_obj = UB(**usage_obj)
        except Exception:
            pass

    price_rows = db.query(CompetitorPrice).filter(CompetitorPrice.is_current.is_(True)).all()
    price_dicts = []
    for p in price_rows:
        price_dicts.append(
            {
                "id": p.id,
                "competitor": p.competitor,
                "model_match": p.model_match,
                "input_per_1m_usd": p.input_per_1m_usd,
                "output_per_1m_usd": p.output_per_1m_usd,
                "cache_read_per_1m_usd": p.cache_read_per_1m_usd,
                "reasoning_pricing_note": p.reasoning_pricing_note,
                "source_url": p.source_url,
                "verification_date": p.verification_date.isoformat() if p.verification_date else None,
                "confidence": p.confidence,
            }
        )
    sub_rows = db.query(CompetitorSubscription).all()
    sub_dicts = [
        {
            "competitor": s.competitor,
            "plan_name": s.plan_name,
            "price_monthly_usd": s.price_monthly_usd,
            "usage_limit_desc": s.usage_limit_desc,
            "limit_window": s.limit_window,
            "allowance_model": s.allowance_model,
            "source_url": s.source_url,
            "verification_date": s.verification_date.isoformat() if s.verification_date else None,
            "evidence": s.evidence,
        }
        for s in sub_rows
    ]

    execution_record = {
        "id": exec_obj.id,
        "organization_id": exec_obj.organization_id,
        "user_id": exec_obj.user_id,
        "status": str(getattr(exec_obj.status, "value", exec_obj.status)),
        "mode": str(getattr(exec_obj.mode, "value", exec_obj.mode)),
        "profile": str(getattr(exec_obj.profile, "value", exec_obj.profile)),
        "prompt": exec_obj.prompt,
        "total_cost": float(exec_obj.total_cost) if exec_obj.total_cost is not None else None,
        "started_at": exec_obj.started_at.isoformat() if exec_obj.started_at else None,
        "finished_at": exec_obj.finished_at.isoformat() if exec_obj.finished_at else None,
    }

    build_fn = getattr(report_builder, "build_efficiency_report", None)
    if not callable(build_fn):
        build_fn = getattr(report_builder, "build", None)
    if not callable(build_fn):
        raise HTTPException(status_code=501, detail="Cost intelligence service unavailable: no build function")

    try:
        result = build_fn(
            execution_record=execution_record,
            usage=usage_obj,
            price_rows=price_dicts,
            sub_rows=sub_dicts,
            validation={},
        )
    except TypeError:
        try:
            result = build_fn(execution_record, usage_obj, price_dicts, sub_dicts, {})
        except Exception as exc:
            raise HTTPException(status_code=501, detail=f"Cost intelligence build unavailable: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=501, detail=f"Cost intelligence build unavailable: {exc}")

    if hasattr(result, "model_dump"):
        result = result.model_dump()
    if not isinstance(result, dict):
        result = {"counterfactuals": result}

    models_used = result.get("models_used")
    if models_used is None:
        models_used = list({r.model_id for r in usage_rows if r.model_id is not None})

    report = EfficiencyReport(
        execution_id=execution_id,
        actual_cost_usd=result.get("actual_cost_usd", actual_cost),
        duration_s=result.get("duration_s", duration_s),
        models_used=models_used,
        agents_used=result.get("agents_used"),
        validation_summary=result.get("validation_summary"),
        counterfactuals=result.get("counterfactuals"),
        subscription_impacts=result.get("subscription_impacts"),
        methodology_version=result.get("methodology_version", "1.0"),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


def _get_or_build_report(execution_id: int, user: Any, db: Session) -> EfficiencyReport:
    # verify ownership first (404 for cross-tenant) before any report lookup
    _get_execution(db, execution_id, user)
    report = db.query(EfficiencyReport).filter(EfficiencyReport.execution_id == execution_id).first()
    if report is not None:
        return report
    return _build_efficiency_report(execution_id, user, db)


@router.get("/executions/{execution_id}/efficiency", response_model=EfficiencyReportRead)
def get_efficiency(execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_or_build_report(execution_id, user, db)


@router.get("/executions/{execution_id}/efficiency/detailed", response_model=EfficiencyReportRead)
def get_efficiency_detailed(execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_or_build_report(execution_id, user, db)


# ---------------------------------------------------------------------------
# Monthly reports
# ---------------------------------------------------------------------------
def _month_bounds(month: str):
    try:
        dt = datetime.strptime(month, "%Y-%m")
    except ValueError:
        raise HTTPException(status_code=400, detail="month must be YYYY-MM")
    start = datetime(dt.year, dt.month, 1, tzinfo=timezone.utc)
    if dt.month == 12:
        end = datetime(dt.year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(dt.year, dt.month + 1, 1, tzinfo=timezone.utc)
    return start, end


@router.get("/reports/monthly", response_model=MonthlyReportRead)
def monthly_report(
    month: str = Query(..., description="YYYY-MM"),
    organization_id: int | None = Query(default=None),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if organization_id is not None:
        from app.core.deps import assert_org_access

        org_id = assert_org_access(db, user, organization_id)
    else:
        org_id = primary_org_id(db, user)
    if org_id is None:
        raise HTTPException(status_code=404, detail="No data")

    start, end = _month_bounds(month)

    # stored efficiency reports for org in month — only terminal COMPLETED
    # executions count as completed tasks (queued/created must not inflate it)
    reports = (
        db.query(EfficiencyReport)
        .join(Execution, EfficiencyReport.execution_id == Execution.id)
        .filter(Execution.organization_id == org_id)
        .filter(Execution.status == ExecutionStatus.COMPLETED)
        .filter(EfficiencyReport.created_at >= start)
        .filter(EfficiencyReport.created_at < end)
        .all()
    )
    if not reports:
        raise HTTPException(status_code=404, detail="No data")

    tasks_completed = len(reports)
    total_cost = 0.0
    has_cost = False
    models_set: list[Any] = []
    models_seen: set[str] = set()
    savings: dict[str, Any] = {}
    for r in reports:
        if r.actual_cost_usd is not None:
            total_cost += float(r.actual_cost_usd)
            has_cost = True
        for m in (r.models_used or []):
            key = str(m)
            if key not in models_seen:
                models_seen.add(key)
                models_set.append(m)
        # aggregate counterfactual savings if present
        for cf in (r.counterfactuals or []):
            if isinstance(cf, dict):
                comp = cf.get("competitor")
                central = cf.get("cost_central_usd")
                if comp is not None and central is not None and r.actual_cost_usd is not None:
                    savings.setdefault(comp, 0.0)
                    savings[comp] += float(central) - float(r.actual_cost_usd)

    aggregates = {
        "execution_ids": [r.execution_id for r in reports],
        "report_count": len(reports),
    }

    # upsert monthly report
    existing = (
        db.query(MonthlyReport)
        .filter(
            MonthlyReport.organization_id == org_id,
            MonthlyReport.user_id.is_(None),
            MonthlyReport.year_month == month,
        )
        .first()
    )
    if existing is None:
        existing = MonthlyReport(
            organization_id=org_id,
            user_id=None,
            year_month=month,
        )
        db.add(existing)

    existing.tasks_completed = tasks_completed
    existing.models_used = models_set if models_set else None
    existing.total_cost_usd = total_cost if has_cost else None
    existing.savings_vs_reference = savings if savings else None
    existing.aggregates = aggregates

    db.commit()
    db.refresh(existing)
    return existing
