"""A signed-in user's own usage, and the "Report a problem" form.

Unlike ``/admin/orgs/{id}/usage`` this needs no admin rights and only ever
returns the caller's own records.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.api._tenant import get_execution
from app.api.cost_intelligence import _month_bounds
from app.api.executions import _get_entitlement
from app.core.deps import check_rate_limit, csrf_protect, get_current_user, get_db
from app.models import Execution, Model, ProblemReport, Provider, UsageRecord

router = APIRouter(tags=["usage"])

CAP_KEYS = ("monthly_cap_usd", "monthly_cap", "hard_cap_usd", "max_cost_usd", "cap_usd", "budget")
WARN_AT = 0.8


def _cap(limits: Any) -> float | None:
    for key in CAP_KEYS:
        try:
            value = float((limits or {}).get(key))
        except (AttributeError, TypeError, ValueError):
            continue
        if value > 0:
            return value
    return None


@router.get("/usage/me")
def my_usage(
    month: str | None = Query(default=None, description="YYYY-MM, default the current month"),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    start, end = _month_bounds(month)
    records = (
        db.query(UsageRecord)
        .filter(UsageRecord.user_id == user.id, UsageRecord.created_at >= start, UsageRecord.created_at < end)
        .all()
    )
    mock_ids = {pid for (pid,) in db.query(Provider.id).filter(Provider.is_mock.is_(True))}
    names = {m.id: m.display_name or m.name for m in db.query(Model.id, Model.name, Model.display_name)}

    spend = {"total_cost_usd": 0.0, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "record_count": 0}
    simulated = 0
    by_model: dict[Any, dict[str, Any]] = {}
    days = (end - start).days
    daily = {
        (start + timedelta(days=i)).date().isoformat(): {"cost_usd": 0.0, "tokens": 0, "runs": 0} for i in range(days)
    }
    for r in records:
        if r.provider_id in mock_ids:  # practice runs cost nothing
            simulated += 1
            continue
        cost = float(r.cost_estimate or 0)
        tin, tout = int(r.input_tokens or 0), int(r.output_tokens or 0)
        spend["total_cost_usd"] += cost
        spend["input_tokens"] += tin
        spend["output_tokens"] += tout
        spend["cached_tokens"] += int(r.cached_tokens or 0)
        spend["record_count"] += 1
        bucket = by_model.setdefault(
            r.model_id,
            {"model_id": r.model_id, "name": names.get(r.model_id, "Unknown model"),
             "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "records": 0},
        )
        bucket["input_tokens"] += tin
        bucket["output_tokens"] += tout
        bucket["cost_usd"] += cost
        bucket["records"] += 1
        d = daily[r.created_at.date().isoformat()]
        d["cost_usd"] += cost
        d["tokens"] += tin + tout

    runs = {"total": 0, "completed": 0, "failed": 0}
    for st, created in db.query(Execution.status, Execution.created_at).filter(
        Execution.user_id == user.id, Execution.created_at >= start, Execution.created_at < end
    ):
        value = str(getattr(st, "value", st)).lower()
        runs["total"] += 1
        if value in runs:
            runs[value] += 1
        daily[created.date().isoformat()]["runs"] += 1

    ent = _get_entitlement(db, user)
    cap = _cap(ent.limits if ent else None)
    used_pct = spend["total_cost_usd"] / cap if cap else None
    return {
        "month": month,
        "spend": spend,
        "simulated_records": simulated,
        "usage_by_model": sorted(by_model.values(), key=lambda b: b["cost_usd"], reverse=True),
        "daily": [{"day": k, **v} for k, v in daily.items()],
        "runs": runs,
        "plan": str(getattr(ent.tier, "value", ent.tier)) if ent else "BASIC",
        "limit": {
            "cap_usd": cap,
            "used_pct": used_pct,
            "state": None if used_pct is None else "reached" if used_pct >= 1 else "near" if used_pct >= WARN_AT else "ok",
        },
    }


class ProblemReportIn(BaseModel):
    message: str = Field(min_length=5, max_length=4000)
    page: str | None = Field(default=None, max_length=255)
    execution_id: int | None = None

    @field_validator("message", mode="before")
    @classmethod
    def _strip(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v


@router.post("/problem-reports", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)])
def report_problem(
    body: ProblemReportIn, user=Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    check_rate_limit(f"problem-report:{user.id}", limit=10, window_seconds=3600)
    if body.execution_id is not None:
        get_execution(db, body.execution_id, user, "viewer")  # 404 unless it is theirs
    report = ProblemReport(
        user_id=user.id, execution_id=body.execution_id, message=body.message, page=body.page, status="open"
    )
    db.add(report)
    db.commit()
    return {"id": report.id, "status": report.status}
