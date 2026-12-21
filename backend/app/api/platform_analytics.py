"""Platform owner analytics: users, usage, OpenCode spend and operating costs.

This is the team's own view of the whole platform (all organizations), not a
tenant view. Access needs ``is_admin`` and, when ``PLATFORM_ADMIN_EMAILS`` is
set, an email on that list.

Money conventions:
* Usage spend comes from ``usage_records.cost_estimate`` (USD, metered at the
  model's list price). Usage on mock providers is left out unless asked for.
* "OpenCode" usage is usage on providers whose kind is ``opencode`` (or whose
  base URL points at opencode.ai).
* Operating costs are entered by hand (OpenCode Go/Zen, hosting, domains...).
  Recurring costs are prorated by day over the selected range.
* Revenue is in EUR (subscription prices) and converted with
  ``ANALYTICS_EUR_USD_RATE`` for the margin figures.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import csrf_protect, get_db, require_admin
from app.models import (
    Conversation,
    Entitlement,
    Execution,
    ExecutionStatus,
    Message,
    Model,
    OperatingCost,
    Organization,
    Provider,
    Subscription,
    UsageRecord,
    User,
)

router = APIRouter(prefix="/admin/analytics", tags=["admin-analytics"])

VENDORS = ("opencode", "hosting", "domain", "email", "payments", "other")
CATEGORIES = ("subscription", "usage", "topup", "infrastructure", "other")
PERIODS = ("monthly", "yearly", "one_time")
DAYS_PER_MONTH = 365.25 / 12


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------
def require_platform_admin(user=Depends(require_admin)):
    allowed = {e.strip().lower() for e in (settings.PLATFORM_ADMIN_EMAILS or "").split(",") if e.strip()}
    if allowed and (getattr(user, "email", "") or "").lower() not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Platform admin required")
    return user


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _range(days: int) -> tuple[datetime, datetime, list[str]]:
    end = datetime.now(timezone.utc)
    start_day = (end - timedelta(days=days - 1)).date()
    start = datetime.combine(start_day, datetime.min.time(), tzinfo=timezone.utc)
    day_keys = [(start_day + timedelta(days=i)).isoformat() for i in range(days)]
    return start, end, day_keys


def _day(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()[:10]
    return str(value)[:10]


def _f(v: Any) -> float:
    return float(v) if v is not None else 0.0


def _enum_val(v: Any) -> str:
    return str(getattr(v, "value", v))


def _opencode_provider_ids(db: Session) -> set[int]:
    rows = db.query(Provider.id, Provider.kind, Provider.base_url).all()
    out = set()
    for pid, kind, base_url in rows:
        if (kind or "").lower() == "opencode" or "opencode.ai" in (base_url or "").lower():
            out.add(pid)
    return out


def _mock_provider_ids(db: Session) -> set[int]:
    return {pid for (pid,) in db.query(Provider.id).filter(Provider.is_mock.is_(True)).all()}


def _usage_query(db: Session, start: datetime, end: datetime, include_mock: bool):
    q = db.query(UsageRecord).filter(UsageRecord.created_at >= start, UsageRecord.created_at <= end)
    if not include_mock:
        mock_ids = _mock_provider_ids(db)
        if mock_ids:
            q = q.filter(or_(UsageRecord.provider_id.is_(None), ~UsageRecord.provider_id.in_(mock_ids)))
    return q


def _cost_in_range(cost: OperatingCost, start: datetime, end: datetime) -> float:
    """Portion of an operating cost that falls inside [start, end]."""
    c_start = _utc(cost.starts_on)
    c_end = _utc(cost.ends_on)
    amount = _f(cost.amount_usd)
    if cost.billing_period == "one_time":
        return amount if c_start and start <= c_start <= end else 0.0
    lo = max(start, c_start) if c_start else start
    hi = min(end, c_end) if c_end else end
    if hi <= lo:
        return 0.0
    days = (hi - lo).total_seconds() / 86400.0
    per_day = amount / DAYS_PER_MONTH if cost.billing_period == "monthly" else amount / 365.25
    return per_day * days


def _monthly_equivalent(cost: OperatingCost, now: datetime) -> float:
    c_start, c_end = _utc(cost.starts_on), _utc(cost.ends_on)
    if cost.billing_period == "one_time":
        return 0.0
    if (c_start and c_start > now) or (c_end and c_end < now):
        return 0.0
    amount = _f(cost.amount_usd)
    return amount if cost.billing_period == "monthly" else amount / 12.0


def _user_tiers(db: Session) -> dict[int, str]:
    return {
        e.user_id: _enum_val(e.tier)
        for e in db.query(Entitlement.user_id, Entitlement.tier).filter(Entitlement.user_id.isnot(None)).all()
    }


def _tier_prices() -> dict[str, float]:
    try:
        from app.services.billing import TIER_PRICE_EUR

        return {k: float(v) for k, v in TIER_PRICE_EUR.items()}
    except Exception:
        return {}


def _collected_revenue_eur(db: Session, start: datetime, end: datetime) -> float:
    try:
        from app.services.billing import Invoice
    except Exception:
        return 0.0
    if Invoice is None:
        return 0.0
    try:
        total = (
            db.query(func.coalesce(func.sum(Invoice.amount_eur), 0))
            .filter(Invoice.status == "paid", Invoice.created_at >= start, Invoice.created_at <= end)
            .scalar()
        )
        return _f(total)
    except Exception:
        db.rollback()
        return 0.0


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
@router.get("/overview")
def overview(
    days: int = Query(default=30, ge=1, le=366),
    include_mock: bool = Query(default=False),
    user=Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    start, end, day_keys = _range(days)
    now = end
    opencode_ids = _opencode_provider_ids(db)

    # ---- Users -----------------------------------------------------------
    users = db.query(User.id, User.email, User.created_at, User.is_active, User.is_admin).all()
    total_users = len(users)
    new_users = [u for u in users if _utc(u.created_at) and _utc(u.created_at) >= start]
    signups_by_day: dict[str, int] = defaultdict(int)
    for u in new_users:
        signups_by_day[_day(u.created_at)] += 1

    exec_rows = (
        db.query(Execution.id, Execution.user_id, Execution.status, Execution.created_at, Execution.mode)
        .filter(Execution.created_at >= start, Execution.created_at <= end)
        .all()
    )
    msg_rows = (
        db.query(Conversation.user_id, Message.created_at)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .filter(Message.role == "user", Message.created_at >= start, Message.created_at <= end)
        .all()
    )
    active_by_day: dict[str, set] = defaultdict(set)
    active_users: set[int] = set()
    for r in exec_rows:
        if r.user_id is not None:
            active_users.add(r.user_id)
            active_by_day[_day(r.created_at)].add(r.user_id)
    for r in msg_rows:
        if r.user_id is not None:
            active_users.add(r.user_id)
            active_by_day[_day(r.created_at)].add(r.user_id)

    # Users active in the 7 days before now (WAU) and today (DAU)
    today = now.date().isoformat()
    week_keys = {(now.date() - timedelta(days=i)).isoformat() for i in range(7)}
    wau = set().union(*(active_by_day[k] for k in week_keys if k in active_by_day)) if active_by_day else set()

    tiers: dict[str, int] = defaultdict(int)
    subs = db.query(Subscription.organization_id, Subscription.tier, Subscription.status).all()
    org_tier: dict[int, str] = {}
    for s in subs:
        if str(s.status).lower() in ("active", "trial", "test"):
            org_tier[s.organization_id] = _enum_val(s.tier)
    user_org = dict(db.query(User.id, User.organization_id).all())
    user_tier = _user_tiers(db)
    for uid, _email, *_ in users:
        tiers[user_tier.get(uid) or org_tier.get(user_org.get(uid)) or "NONE"] += 1

    # ---- Executions ------------------------------------------------------
    exec_by_day: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "failed": 0})
    status_counts: dict[str, int] = defaultdict(int)
    mode_counts: dict[str, int] = defaultdict(int)
    for r in exec_rows:
        st = _enum_val(r.status)
        status_counts[st] += 1
        mode_counts[_enum_val(r.mode)] += 1
        d = exec_by_day[_day(r.created_at)]
        d["total"] += 1
        if st == ExecutionStatus.FAILED.value:
            d["failed"] += 1
    completed = status_counts.get(ExecutionStatus.COMPLETED.value, 0)
    failed = status_counts.get(ExecutionStatus.FAILED.value, 0)
    finished = completed + failed
    conversations = (
        db.query(func.count(Conversation.id))
        .filter(Conversation.created_at >= start, Conversation.created_at <= end)
        .scalar()
        or 0
    )

    # ---- Usage -----------------------------------------------------------
    usage = _usage_query(db, start, end, include_mock).all()
    model_names = {
        m.id: (m.display_name or m.name, m.provider_id)
        for m in db.query(Model.id, Model.name, Model.display_name, Model.provider_id).all()
    }
    provider_names = {p.id: (p.name, p.kind) for p in db.query(Provider.id, Provider.name, Provider.kind).all()}
    tot = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "cost_usd": 0.0, "records": 0}
    oc = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "records": 0}
    usage_by_day: dict[str, dict[str, float]] = defaultdict(
        lambda: {"cost_usd": 0.0, "opencode_cost_usd": 0.0, "input_tokens": 0, "output_tokens": 0}
    )
    by_model: dict[Any, dict[str, Any]] = {}
    by_provider: dict[Any, dict[str, Any]] = {}
    by_user: dict[Any, dict[str, Any]] = {}
    oc_month_cost = 0.0
    month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    for r in usage:
        cost = _f(r.cost_estimate)
        it, ot = int(r.input_tokens or 0), int(r.output_tokens or 0)
        tot["input_tokens"] += it
        tot["output_tokens"] += ot
        tot["cached_tokens"] += int(r.cached_tokens or 0)
        tot["cost_usd"] += cost
        tot["records"] += 1
        dk = _day(r.created_at)
        bd = usage_by_day[dk]
        bd["cost_usd"] += cost
        bd["input_tokens"] += it
        bd["output_tokens"] += ot
        is_oc = r.provider_id in opencode_ids
        if is_oc:
            oc["input_tokens"] += it
            oc["output_tokens"] += ot
            oc["cost_usd"] += cost
            oc["records"] += 1
            bd["opencode_cost_usd"] += cost
        mname, _ = model_names.get(r.model_id, (None, None))
        bm = by_model.setdefault(
            r.model_id,
            {"model_id": r.model_id, "name": mname or "Unknown model", "provider": provider_names.get(r.provider_id, ("Unknown", ""))[0],
             "records": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0},
        )
        bm["records"] += 1
        bm["input_tokens"] += it
        bm["output_tokens"] += ot
        bm["cost_usd"] += cost
        pname, pkind = provider_names.get(r.provider_id, ("Unknown", ""))
        bp = by_provider.setdefault(
            r.provider_id,
            {"provider_id": r.provider_id, "name": pname, "kind": pkind, "is_opencode": is_oc,
             "records": 0, "tokens": 0, "cost_usd": 0.0},
        )
        bp["records"] += 1
        bp["tokens"] += it + ot
        bp["cost_usd"] += cost
        bu = by_user.setdefault(r.user_id, {"cost_usd": 0.0, "tokens": 0})
        bu["cost_usd"] += cost
        bu["tokens"] += it + ot

    # OpenCode usage this calendar month (for plan allowance), independent of range.
    if opencode_ids:
        q = _usage_query(db, month_start, now, include_mock).filter(UsageRecord.provider_id.in_(opencode_ids))
        oc_month_cost = sum(_f(r.cost_estimate) for r in q.all())

    # ---- Operating costs ---------------------------------------------------
    costs = db.query(OperatingCost).all()
    fixed_in_range = 0.0
    fixed_by_vendor: dict[str, float] = defaultdict(float)
    monthly_burn = 0.0
    oc_monthly = 0.0
    oc_allowance = 0.0
    for c in costs:
        part = _cost_in_range(c, start, end)
        fixed_in_range += part
        fixed_by_vendor[c.vendor] += part
        m = _monthly_equivalent(c, now)
        monthly_burn += m
        if c.vendor == "opencode":
            oc_monthly += m
            if m > 0 and c.allowance_usd is not None:
                oc_allowance += _f(c.allowance_usd) if c.billing_period == "monthly" else _f(c.allowance_usd) / 12.0

    # ---- Revenue ----------------------------------------------------------
    prices = _tier_prices()
    rate = float(settings.ANALYTICS_EUR_USD_RATE or 1.0)
    subs_by_tier: dict[str, int] = defaultdict(int)
    for t in org_tier.values():
        subs_by_tier[t] += 1
    mrr_eur = sum(prices.get(t, 0.0) * n for t, n in subs_by_tier.items())
    collected_eur = _collected_revenue_eur(db, start, end)

    revenue_in_range_usd = collected_eur * rate
    total_cost_in_range = tot["cost_usd"] + fixed_in_range
    # OpenCode-only spend: plans/top-ups entered for OpenCode. Metered usage on
    # a plan is covered by the plan, so it is shown as "list-price value used".
    opencode_spend_in_range = fixed_by_vendor.get("opencode", 0.0)

    # ---- Top users ---------------------------------------------------------
    email_by_id = {u.id: u.email for u in users}
    exec_count_by_user: dict[Any, int] = defaultdict(int)
    for r in exec_rows:
        exec_count_by_user[r.user_id] += 1
    top_users = sorted(
        (
            {
                "user_id": uid,
                "email": email_by_id.get(uid, "deleted user"),
                "executions": exec_count_by_user.get(uid, 0),
                "tokens": v["tokens"],
                "cost_usd": round(v["cost_usd"], 6),
            }
            for uid, v in by_user.items()
            if uid is not None
        ),
        key=lambda x: x["cost_usd"],
        reverse=True,
    )[:10]

    recent_failures = [
        {
            "id": e.id,
            "user_email": email_by_id.get(e.user_id),
            "error": (e.error or "")[:240],
            "created_at": _utc(e.created_at).isoformat() if e.created_at else None,
        }
        for e in db.query(Execution)
        .filter(Execution.status == ExecutionStatus.FAILED, Execution.created_at >= start)
        .order_by(Execution.created_at.desc())
        .limit(8)
        .all()
    ]

    daily = []
    for k in day_keys:
        u = usage_by_day.get(k, {})
        e = exec_by_day.get(k, {})
        daily.append(
            {
                "day": k,
                "signups": signups_by_day.get(k, 0),
                "active_users": len(active_by_day.get(k, ())),
                "executions": e.get("total", 0),
                "failed": e.get("failed", 0),
                "cost_usd": round(u.get("cost_usd", 0.0), 6),
                "opencode_cost_usd": round(u.get("opencode_cost_usd", 0.0), 6),
                "input_tokens": int(u.get("input_tokens", 0)),
                "output_tokens": int(u.get("output_tokens", 0)),
            }
        )

    return {
        "range": {"start": start.isoformat(), "end": end.isoformat(), "days": days, "include_mock": include_mock},
        "users": {
            "total": total_users,
            "new": len(new_users),
            "active": len(active_users),
            "active_today": len(active_by_day.get(today, ())),
            "active_7d": len(wau),
            "admins": sum(1 for u in users if u.is_admin),
            "disabled": sum(1 for u in users if not u.is_active),
            "organizations": db.query(func.count(Organization.id)).scalar() or 0,
            "by_tier": dict(tiers),
        },
        "activity": {
            "executions": len(exec_rows),
            "completed": completed,
            "failed": failed,
            "success_rate": (completed / finished) if finished else None,
            "by_status": dict(status_counts),
            "by_mode": dict(mode_counts),
            "conversations": int(conversations),
            "user_messages": len(msg_rows),
        },
        "usage": {
            **{k: (round(v, 6) if isinstance(v, float) else v) for k, v in tot.items()},
            "avg_cost_per_execution": (tot["cost_usd"] / len(exec_rows)) if exec_rows else None,
        },
        "opencode": {
            "configured": bool(opencode_ids),
            "metered_cost_usd": round(oc["cost_usd"], 6),
            "input_tokens": oc["input_tokens"],
            "output_tokens": oc["output_tokens"],
            "records": oc["records"],
            "share_of_usage": (oc["cost_usd"] / tot["cost_usd"]) if tot["cost_usd"] else None,
            "plan_monthly_usd": round(oc_monthly, 2),
            "plan_spend_in_range_usd": round(opencode_spend_in_range, 2),
            "allowance_monthly_usd": round(oc_allowance, 2) if oc_allowance else None,
            "metered_this_month_usd": round(oc_month_cost, 6),
            "allowance_used_pct": (oc_month_cost / oc_allowance) if oc_allowance else None,
        },
        "costs": {
            "monthly_burn_usd": round(monthly_burn, 2),
            "fixed_in_range_usd": round(fixed_in_range, 2),
            "by_vendor_in_range": {k: round(v, 2) for k, v in fixed_by_vendor.items()},
            "metered_usage_in_range_usd": round(tot["cost_usd"], 6),
            "total_in_range_usd": round(total_cost_in_range, 2),
        },
        "revenue": {
            "currency": "EUR",
            "eur_usd_rate": rate,
            "subscriptions_by_tier": dict(subs_by_tier),
            "list_mrr_eur": round(mrr_eur, 2),
            "collected_in_range_eur": round(collected_eur, 2),
            "collected_in_range_usd": round(revenue_in_range_usd, 2),
        },
        "margin": {
            "revenue_usd": round(revenue_in_range_usd, 2),
            "costs_usd": round(total_cost_in_range, 2),
            "net_usd": round(revenue_in_range_usd - total_cost_in_range, 2),
            "cost_per_active_user_usd": (total_cost_in_range / len(active_users)) if active_users else None,
        },
        "daily": daily,
        "by_model": sorted(
            ({**v, "cost_usd": round(v["cost_usd"], 6)} for v in by_model.values()),
            key=lambda x: (x["cost_usd"], x["records"]),
            reverse=True,
        )[:12],
        "by_provider": sorted(
            ({**v, "cost_usd": round(v["cost_usd"], 6)} for v in by_provider.values()),
            key=lambda x: x["cost_usd"],
            reverse=True,
        ),
        "top_users": top_users,
        "recent_failures": recent_failures,
    }


# ---------------------------------------------------------------------------
# Users table
# ---------------------------------------------------------------------------
@router.get("/users")
def users_table(
    days: int = Query(default=30, ge=1, le=366),
    search: str | None = Query(default=None, max_length=255),
    sort: Literal["cost", "executions", "last_active", "created", "tokens"] = Query(default="cost"),
    limit: int = Query(default=100, ge=1, le=500),
    include_mock: bool = Query(default=False),
    user=Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    start, end, _ = _range(days)
    q = db.query(User)
    if search:
        like = f"%{search.strip().lower()}%"
        q = q.filter(or_(func.lower(User.email).like(like), func.lower(func.coalesce(User.full_name, "")).like(like)))
    people = q.all()
    ids = [u.id for u in people]
    if not ids:
        return {"range": {"days": days}, "total": 0, "users": []}

    org_names = dict(db.query(Organization.id, Organization.name).all())
    org_tier = {
        s.organization_id: _enum_val(s.tier)
        for s in db.query(Subscription.organization_id, Subscription.tier, Subscription.status).all()
        if str(s.status).lower() in ("active", "trial", "test")
    }
    user_tier = _user_tiers(db)

    stats: dict[int, dict[str, Any]] = {
        uid: {"executions": 0, "failed": 0, "cost_usd": 0.0, "tokens": 0, "last_active": None, "lifetime_cost_usd": 0.0}
        for uid in ids
    }
    for uid, st, created in (
        db.query(Execution.user_id, Execution.status, Execution.created_at)
        .filter(Execution.user_id.in_(ids), Execution.created_at >= start)
        .all()
    ):
        s = stats[uid]
        s["executions"] += 1
        if _enum_val(st) == ExecutionStatus.FAILED.value:
            s["failed"] += 1
    for uid, last in (
        db.query(Execution.user_id, func.max(Execution.created_at)).filter(Execution.user_id.in_(ids)).group_by(Execution.user_id).all()
    ):
        stats[uid]["last_active"] = _utc(last)
    for uid, last in (
        db.query(Conversation.user_id, func.max(Message.created_at))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .filter(Conversation.user_id.in_(ids), Message.role == "user")
        .group_by(Conversation.user_id)
        .all()
    ):
        cur = stats[uid]["last_active"]
        last = _utc(last)
        if last and (cur is None or last > cur):
            stats[uid]["last_active"] = last

    mock_ids = set() if include_mock else _mock_provider_ids(db)
    for r in db.query(UsageRecord.user_id, UsageRecord.provider_id, UsageRecord.cost_estimate, UsageRecord.input_tokens,
                      UsageRecord.output_tokens, UsageRecord.created_at).filter(UsageRecord.user_id.in_(ids)).all():
        if r.provider_id in mock_ids:
            continue
        s = stats[r.user_id]
        c = _f(r.cost_estimate)
        s["lifetime_cost_usd"] += c
        created = _utc(r.created_at)
        if created and created >= start:
            s["cost_usd"] += c
            s["tokens"] += int(r.input_tokens or 0) + int(r.output_tokens or 0)

    rows = []
    for u in people:
        s = stats[u.id]
        rows.append(
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "is_active": u.is_active,
                "is_admin": u.is_admin,
                "organization": org_names.get(u.organization_id),
                "tier": user_tier.get(u.id) or org_tier.get(u.organization_id) or "NONE",
                "created_at": _utc(u.created_at).isoformat() if u.created_at else None,
                "last_active": s["last_active"].isoformat() if s["last_active"] else None,
                "executions": s["executions"],
                "failed": s["failed"],
                "tokens": s["tokens"],
                "cost_usd": round(s["cost_usd"], 6),
                "lifetime_cost_usd": round(s["lifetime_cost_usd"], 6),
            }
        )
    key = {
        "cost": lambda r: r["cost_usd"],
        "executions": lambda r: r["executions"],
        "tokens": lambda r: r["tokens"],
        "last_active": lambda r: r["last_active"] or "",
        "created": lambda r: r["created_at"] or "",
    }[sort]
    rows.sort(key=key, reverse=True)
    return {"range": {"days": days}, "total": len(rows), "users": rows[:limit]}


# ---------------------------------------------------------------------------
# Operating costs CRUD
# ---------------------------------------------------------------------------
class OperatingCostIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    vendor: str = "other"
    category: str = "subscription"
    amount_usd: float = Field(ge=0, le=1_000_000)
    billing_period: str = "monthly"
    allowance_usd: float | None = Field(default=None, ge=0, le=1_000_000)
    starts_on: date
    ends_on: date | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("vendor")
    @classmethod
    def _vendor(cls, v: str) -> str:
        if v not in VENDORS:
            raise ValueError(f"vendor must be one of {', '.join(VENDORS)}")
        return v

    @field_validator("category")
    @classmethod
    def _category(cls, v: str) -> str:
        if v not in CATEGORIES:
            raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
        return v

    @field_validator("billing_period")
    @classmethod
    def _period(cls, v: str) -> str:
        if v not in PERIODS:
            raise ValueError(f"billing_period must be one of {', '.join(PERIODS)}")
        return v


def _as_dt(d: date | None) -> datetime | None:
    return datetime.combine(d, datetime.min.time(), tzinfo=timezone.utc) if d else None


def _is_current(c: OperatingCost, now: datetime) -> bool:
    c_end = _utc(c.ends_on)
    if c.billing_period == "one_time":
        return True
    return not (c_end and c_end < now)


def _cost_out(c: OperatingCost) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {
        "id": c.id,
        "name": c.name,
        "vendor": c.vendor,
        "category": c.category,
        "amount_usd": _f(c.amount_usd),
        "billing_period": c.billing_period,
        "allowance_usd": _f(c.allowance_usd) if c.allowance_usd is not None else None,
        "starts_on": _day(c.starts_on),
        "ends_on": _day(c.ends_on) if c.ends_on else None,
        "notes": c.notes,
        "monthly_equivalent_usd": round(_monthly_equivalent(c, now), 2),
        "is_current": _is_current(c, now),
    }


def _apply(c: OperatingCost, body: OperatingCostIn) -> None:
    if body.ends_on and body.ends_on < body.starts_on:
        raise HTTPException(status_code=422, detail="ends_on must be on or after starts_on")
    c.name = body.name.strip()
    c.vendor = body.vendor
    c.category = body.category
    c.amount_usd = body.amount_usd
    c.billing_period = body.billing_period
    c.allowance_usd = body.allowance_usd
    c.starts_on = _as_dt(body.starts_on)
    c.ends_on = _as_dt(body.ends_on)
    c.notes = (body.notes or "").strip() or None


def _audit(db: Session, user, action: str, cost_id: int | None, request: Request | None) -> None:
    try:
        from app.core.audit_hook import audit_event

        audit_event(
            db,
            action,
            user_id=getattr(user, "id", None),
            organization_id=getattr(user, "organization_id", None),
            details={"operating_cost_id": cost_id},
            request=request,
        )
    except Exception:
        pass


@router.get("/costs")
def list_costs(user=Depends(require_platform_admin), db: Session = Depends(get_db)):
    rows = db.query(OperatingCost).order_by(OperatingCost.starts_on.desc(), OperatingCost.id.desc()).all()
    return [_cost_out(c) for c in rows]


@router.post("/costs", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)])
def create_cost(body: OperatingCostIn, request: Request, user=Depends(require_platform_admin), db: Session = Depends(get_db)):
    c = OperatingCost(created_by=getattr(user, "id", None))
    _apply(c, body)
    db.add(c)
    db.commit()
    db.refresh(c)
    _audit(db, user, "admin.operating_cost_create", c.id, request)
    return _cost_out(c)


@router.put("/costs/{cost_id}", dependencies=[Depends(csrf_protect)])
def update_cost(cost_id: int, body: OperatingCostIn, request: Request, user=Depends(require_platform_admin), db: Session = Depends(get_db)):
    c = db.get(OperatingCost, cost_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Cost not found")
    _apply(c, body)
    db.commit()
    db.refresh(c)
    _audit(db, user, "admin.operating_cost_update", c.id, request)
    return _cost_out(c)


@router.delete("/costs/{cost_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)])
def delete_cost(cost_id: int, request: Request, user=Depends(require_platform_admin), db: Session = Depends(get_db)):
    c = db.get(OperatingCost, cost_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Cost not found")
    db.delete(c)
    db.commit()
    _audit(db, user, "admin.operating_cost_delete", cost_id, request)
    return None
