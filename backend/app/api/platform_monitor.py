"""Internal dashboard: alerts, OpenCode status, users' issues, one user's detail."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.platform_analytics import (
    _day,
    _enum_val,
    _f,
    _mock_provider_ids,
    _range,
    _user_tiers,
    _utc,
    require_platform_admin,
)
from app.core.deps import csrf_protect, get_db
from app.models import (
    Execution,
    ExecutionStatus,
    Model,
    Organization,
    PlatformAlert,
    ProblemReport,
    UsageRecord,
    User,
)
from app.services import opencode_monitor
from app.services.feedback import model_outcomes
from app.services.platform_alerts import alert_out, resolve

router = APIRouter(prefix="/admin/analytics", tags=["admin-analytics"])


def _iso(dt: datetime | None) -> str | None:
    dt = _utc(dt)
    return dt.isoformat() if dt else None


# ---------------------------------------------------------------------------
# Alerts and OpenCode
# ---------------------------------------------------------------------------
@router.get("/alerts")
def list_alerts(user=Depends(require_platform_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    active = db.query(PlatformAlert).filter(PlatformAlert.open_key.isnot(None)).all()
    active.sort(key=lambda a: (a.acknowledged_at is not None, a.severity != "critical", -a.id))
    past = (
        db.query(PlatformAlert)
        .filter(PlatformAlert.open_key.is_(None))
        .order_by(PlatformAlert.resolved_at.desc())
        .limit(20)
        .all()
    )
    return {
        "open": [alert_out(a) for a in active],
        "past": [alert_out(a) for a in past],
        "open_reports": db.query(ProblemReport).filter(ProblemReport.status == "open").count(),
    }


@router.post("/alerts/{alert_id}/{action}", dependencies=[Depends(csrf_protect)])
def update_alert(
    alert_id: int,
    action: Literal["acknowledge", "resolve"],
    user=Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    alert = db.get(PlatformAlert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    if alert.open_key is not None:
        if action == "resolve":
            resolve(db, alert)
        else:
            alert.acknowledged_at = datetime.now(timezone.utc)
            db.commit()
    return alert_out(alert)


@router.get("/opencode")
def opencode_status(user=Depends(require_platform_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    return opencode_monitor.status(db)


@router.post("/opencode/check", dependencies=[Depends(csrf_protect)])
def opencode_check(user=Depends(require_platform_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    return opencode_monitor.run_check(db)


# ---------------------------------------------------------------------------
# Issues
# ---------------------------------------------------------------------------
def _error_group(error: str | None) -> str:
    """Same cause, same group: drop ids, numbers and quoted values."""
    text = " ".join((error or "").split())
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "…", text)
    text = re.sub(r"\b[0-9a-f]{8,}(?:-[0-9a-f]+)*\b", "…", text, flags=re.I)
    text = re.sub(r"\d+", "#", text)
    return text[:200] or "No error message"


@router.get("/issues")
def issues(
    days: int = Query(default=30, ge=1, le=366),
    user=Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    start, _, _ = _range(days)
    emails = dict(db.query(User.id, User.email).all())

    groups: dict[str, dict[str, Any]] = {}
    failed = (
        db.query(Execution.id, Execution.user_id, Execution.error, Execution.created_at)
        .filter(Execution.status == ExecutionStatus.FAILED, Execution.created_at >= start)
        .order_by(Execution.id.desc())
        .all()
    )
    for e in failed:
        g = groups.setdefault(
            _error_group(e.error),
            {"example": (e.error or "")[:500], "count": 0, "users": set(), "last_run_id": e.id,
             "last_seen": _iso(e.created_at)},
        )
        g["count"] += 1
        if e.user_id is not None:
            g["users"].add(e.user_id)
    errors = [
        {
            "error": key,
            **{k: g[k] for k in ("example", "count", "last_run_id", "last_seen")},
            "users_affected": len(g["users"]),
            "user_emails": sorted(emails[u] for u in g["users"] if u in emails)[:5],
        }
        for key, g in groups.items()
    ]
    errors.sort(key=lambda g: g["count"], reverse=True)

    reports = (
        db.query(ProblemReport)
        .filter((ProblemReport.status == "open") | (ProblemReport.created_at >= start))
        .order_by(ProblemReport.status, ProblemReport.id.desc())  # "open" sorts before "resolved"
        .limit(200)
        .all()
    )

    o = model_outcomes.c
    disliked = db.execute(
        model_outcomes.select()
        .where(o.created_at >= start, (o.accepted.is_(False)) | (o.user_rating <= 2))
        .order_by(o.id.desc())
        .limit(50)
    ).mappings().all()
    run_user = dict(
        db.query(Execution.id, Execution.user_id).filter(Execution.id.in_([d["execution_id"] for d in disliked])).all()
    )
    model_names = {m.id: m.display_name or m.name for m in db.query(Model.id, Model.name, Model.display_name)}
    return {
        "failed_runs": len(failed),
        "errors": errors[:50],
        "reports": [_report_out(r, emails) for r in reports],
        "disliked": [
            {
                "run_id": d["execution_id"],
                "user_email": emails.get(run_user.get(d["execution_id"])),
                "model": model_names.get(d["model_id"], "Unknown model"),
                "rating": d["user_rating"],
                "created_at": _iso(d["created_at"]),
            }
            for d in disliked
        ],
    }


def _report_out(r: ProblemReport, emails: dict[int, str]) -> dict[str, Any]:
    return {
        "id": r.id,
        "user_id": r.user_id,
        "user_email": emails.get(r.user_id),
        "run_id": r.execution_id,
        "message": r.message,
        "page": r.page,
        "status": r.status,
        "created_at": _iso(r.created_at),
    }


class ReportUpdate(BaseModel):
    status: Literal["open", "resolved"]


@router.patch("/reports/{report_id}", dependencies=[Depends(csrf_protect)])
def update_report(
    report_id: int, body: ReportUpdate, user=Depends(require_platform_admin), db: Session = Depends(get_db)
) -> dict[str, Any]:
    r = db.get(ProblemReport, report_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Report not found")
    r.status = body.status
    db.commit()
    return _report_out(r, dict(db.query(User.id, User.email).filter(User.id == r.user_id).all()))


# ---------------------------------------------------------------------------
# One user
# ---------------------------------------------------------------------------
@router.get("/users/{user_id}")
def user_detail(
    user_id: int,
    days: int = Query(default=30, ge=1, le=366),
    user=Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Usage and problems of one user. Prompts are left out on purpose."""
    person = db.get(User, user_id)
    if person is None:
        raise HTTPException(status_code=404, detail="User not found")
    start, _, day_keys = _range(days)
    mock_ids = _mock_provider_ids(db)
    names = {m.id: m.display_name or m.name for m in db.query(Model.id, Model.name, Model.display_name)}
    daily = {k: {"cost_usd": 0.0, "runs": 0} for k in day_keys}
    by_model: dict[Any, dict[str, Any]] = {}
    totals = {"cost_usd": 0.0, "tokens": 0, "runs": 0, "failed": 0}
    for r in db.query(UsageRecord).filter(UsageRecord.user_id == user_id, UsageRecord.created_at >= start):
        if r.provider_id in mock_ids:
            continue
        cost, tokens = _f(r.cost_estimate), int(r.input_tokens or 0) + int(r.output_tokens or 0)
        totals["cost_usd"] += cost
        totals["tokens"] += tokens
        m = by_model.setdefault(
            r.model_id, {"name": names.get(r.model_id, "Unknown model"), "calls": 0, "tokens": 0, "cost_usd": 0.0}
        )
        m["calls"] += 1
        m["tokens"] += tokens
        m["cost_usd"] += cost
        if _day(r.created_at) in daily:
            daily[_day(r.created_at)]["cost_usd"] += cost

    runs = (
        db.query(Execution.id, Execution.status, Execution.mode, Execution.total_cost, Execution.error, Execution.created_at)
        .filter(Execution.user_id == user_id, Execution.created_at >= start)
        .order_by(Execution.id.desc())
        .all()
    )
    for e in runs:
        totals["runs"] += 1
        totals["failed"] += _enum_val(e.status) == ExecutionStatus.FAILED.value
        if _day(e.created_at) in daily:
            daily[_day(e.created_at)]["runs"] += 1
    org = db.get(Organization, person.organization_id) if person.organization_id else None
    reports = (
        db.query(ProblemReport).filter(ProblemReport.user_id == user_id).order_by(ProblemReport.id.desc()).limit(20).all()
    )
    return {
        "id": person.id,
        "email": person.email,
        "full_name": person.full_name,
        "is_active": person.is_active,
        "is_admin": person.is_admin,
        "organization": org.name if org else None,
        "tier": _user_tiers(db).get(user_id, "NONE"),
        "created_at": _iso(person.created_at),
        "totals": totals,
        "daily": [{"day": k, **v} for k, v in daily.items()],
        "by_model": sorted(by_model.values(), key=lambda m: m["cost_usd"], reverse=True),
        "recent_runs": [
            {
                "id": e.id,
                "status": _enum_val(e.status),
                "mode": _enum_val(e.mode),
                "cost_usd": _f(e.total_cost),
                "error": (e.error or "")[:240] or None,
                "created_at": _iso(e.created_at),
            }
            for e in runs[:25]
        ],
        "reports": [_report_out(r, {person.id: person.email}) for r in reports],
    }
