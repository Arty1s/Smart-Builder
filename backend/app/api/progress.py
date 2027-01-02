"""What a signed-in user has actually done, and why a model was picked.

Everything here is counted from the caller's own finished runs, chats and
projects. Nothing is estimated or rounded up, because the app celebrates it.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api._tenant import get_execution
from app.core.deps import get_current_user, get_db
from app.models import (
    Conversation, Execution, ExecutionEvent, ExecutionStatus, ExecutionTask, Model, Project, Provider, RoutingDecision,
)

router = APIRouter(tags=["progress"])

LEVELS = (0, 1, 3, 7, 15, 25, 40, 60, 90, 130, 180, 250, 350, 500, 700, 1000)
LEVEL_STEP = 500  # past the table, one level per this many tasks
ACTIVITY_DAYS = 182
REST_EVERY = 7  # one missed day in this many never breaks a streak


def level_for(total: int) -> dict[str, int]:
    if total < LEVELS[-1]:
        number = sum(1 for floor in LEVELS if floor <= total)
        return {"number": number, "floor": LEVELS[number - 1], "next": LEVELS[number]}
    extra = (total - LEVELS[-1]) // LEVEL_STEP
    floor = LEVELS[-1] + extra * LEVEL_STEP
    return {"number": len(LEVELS) + extra, "floor": floor, "next": floor + LEVEL_STEP}


def streaks(active: Iterable[date], today: date) -> dict[str, Any]:
    """Active days in a row. A single missed day is a rest day, at most once a week."""
    run = best = 0
    previous: date | None = None
    rest: date | None = None

    def can_rest(missed: date) -> bool:
        return rest is None or (missed - rest).days >= REST_EVERY

    for day in sorted(set(active)):
        gap = (day - previous).days - 1 if previous else None
        if gap == 0:
            run += 1
        elif gap == 1 and can_rest(day - timedelta(days=1)):
            run, rest = run + 1, day - timedelta(days=1)
        else:
            run, rest = 1, None
        previous, best = day, max(best, run)

    # Today is still open, so it never counts as missed.
    missed = (today - previous).days - 1 if previous else 0
    alive = previous is not None and (missed <= 0 or (missed == 1 and can_rest(today - timedelta(days=1))))
    return {"current": run if alive else 0, "best": best, "active_today": previous == today}


def _zone(name: str | None) -> Any:
    try:
        return ZoneInfo(name) if name else timezone.utc
    except (KeyError, ValueError, OSError):  # unknown or malformed name
        return timezone.utc


def _local_day(moment: datetime, zone: Any) -> date:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(zone).date()


def _recent_chats(db: Session, user_id: int, limit: int = 3) -> list[dict[str, Any]]:
    rows = (
        db.query(Execution, Conversation.title)
        .join(Conversation, Conversation.id == Execution.conversation_id)
        .filter(Execution.user_id == user_id)
        .order_by(Execution.id.desc())
        .limit(60)
        .all()
    )
    chats: dict[int, dict[str, Any]] = {}
    for execution, title in rows:
        if execution.conversation_id in chats:
            continue
        chats[execution.conversation_id] = {
            "conversation_id": execution.conversation_id,
            "title": title or "Untitled chat",
            "last_prompt": (execution.prompt or "").strip()[:160],
            "status": str(getattr(execution.status, "value", execution.status)),
            "at": execution.created_at,
        }
        if len(chats) == limit:
            break
    return list(chats.values())


@router.get("/progress/me")
def my_progress(
    tz: str | None = Query(default=None, max_length=64, description="IANA time zone, default UTC"),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    zone = _zone(tz)
    today = datetime.now(zone).date()
    done = (
        db.query(Execution.created_at)
        .filter(Execution.user_id == user.id, Execution.status == ExecutionStatus.COMPLETED)
        .order_by(Execution.created_at)
        .all()
    )
    days = Counter(_local_day(created, zone) for (created,) in done)
    total = len(done)
    streak = streaks(days, today)
    monday = today - timedelta(days=today.weekday())
    week = [monday + timedelta(days=i) for i in range(7)]
    # The earliest of the busiest days, so a tie never moves the record.
    best = min(days.items(), key=lambda item: (-item[1], item[0]), default=None)

    projects = db.query(Project.instructions).filter(Project.user_id == user.id).all()
    models_used = (
        db.query(RoutingDecision.selected_model_id)
        .join(Execution, Execution.id == RoutingDecision.execution_id)
        .join(Model, Model.id == RoutingDecision.selected_model_id)
        .join(Provider, Provider.id == Model.provider_id)
        .filter(
            Execution.user_id == user.id,
            Execution.status == ExecutionStatus.COMPLETED,
            Provider.is_mock.is_(False),
        )
        .distinct()
        .count()
    )

    def milestone(key: str, value: int, target: int, at: datetime | None = None) -> dict[str, Any]:
        return {"id": key, "value": min(value, target), "target": target, "earned": value >= target, "earned_at": at}

    milestones = [
        milestone(f"tasks_{n}", total, n, done[n - 1][0] if total >= n else None) for n in (1, 10, 50, 100, 500)
    ]
    milestones += [milestone(f"streak_{n}", streak["best"], n) for n in (3, 7, 30)]
    milestones += [
        milestone("day_5", best[1] if best else 0, 5),
        milestone("project_1", len(projects), 1),
        milestone("models_3", models_used, 3),
    ]

    return {
        "total": total,
        "today": days.get(today, 0),
        "week": [{"day": d.isoformat(), "count": days.get(d, 0), "future": d > today} for d in week],
        "activity": [
            {"day": d.isoformat(), "count": n}
            for d, n in sorted(days.items())
            if d > today - timedelta(days=ACTIVITY_DAYS)
        ],
        "today_date": today.isoformat(),
        "streak": streak,
        "best_day": {"day": best[0].isoformat(), "count": best[1]} if best else None,
        "level": level_for(total),
        "models_used": models_used,
        "milestones": milestones,
        "setup": [
            {"id": "account", "done": True},
            {"id": "first_task", "done": total > 0},
            {"id": "project", "done": bool(projects)},
            {"id": "instructions", "done": any((text or "").strip() for (text,) in projects)},
            {"id": "second_day", "done": len(days) >= 2},
        ],
        "recent_chats": _recent_chats(db, user.id),
    }


def _reasons(picked: dict[str, Any], ranked: list[dict[str, Any]]) -> list[str]:
    """Plain facts about the pick, each one read off the router's own numbers."""
    others = [c for c in ranked if c is not picked]
    if not others:
        return []
    out = []
    if picked["score"] >= max(c["score"] for c in others):
        out.append("best_overall")
    if picked["quality"] and picked["quality"] > max(c["quality"] for c in others):
        out.append("strongest")
    costs = [c["cost"] for c in others if c["cost"] > 0]
    if picked["cost"] > 0 and costs and picked["cost"] < min(costs):
        out.append("cheapest")
    speeds = [c["latency"] for c in others if c["latency"] > 0]
    if picked["latency"] > 0 and speeds and picked["latency"] < min(speeds):
        out.append("fastest")
    return out


@router.get("/executions/{execution_id}/receipt")
def execution_receipt(
    execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    execution = get_execution(db, execution_id, user, "viewer")
    decision = (
        db.query(RoutingDecision)
        .filter(RoutingDecision.execution_id == execution.id)
        .order_by(RoutingDecision.id.desc())
        .first()
    )
    registry = {
        name: {"name": display or name, "provider": provider, "is_mock": bool(is_mock)}
        for name, display, provider, is_mock in db.query(
            Model.name, Model.display_name, Provider.name, Provider.is_mock
        ).join(Provider, Provider.id == Model.provider_id)
    }
    ranked: dict[str, dict[str, Any]] = {}
    for c in (decision.candidates if decision else None) or []:
        name = str(c.get("model_id") or "")
        known = registry.get(name)
        if not known or known["is_mock"] or name in ranked:
            continue
        ranked[name] = {
            "name": known["name"], "provider": known["provider"], "score": float(c.get("score") or 0),
            "quality": float(c.get("bench_score") or 0), "cost": float(c.get("cost_estimate") or 0),
            "latency": float(c.get("latency_estimate") or 0),
        }
    selected = db.get(Model, decision.selected_model_id) if decision and decision.selected_model_id else None
    picked = ranked.get(selected.name) if selected else None
    order = sorted(ranked.values(), key=lambda c: (c is not picked, -c["score"]))

    spec = db.query(ExecutionTask.input).filter(ExecutionTask.execution_id == execution.id).limit(1).scalar()
    strategy = ((spec or {}).get("metadata") or {}).get("strategy") if isinstance(spec, dict) else None

    events = {}
    for event_type, payload in (
        db.query(ExecutionEvent.event_type, ExecutionEvent.payload)
        .filter(ExecutionEvent.execution_id == execution.id, ExecutionEvent.event_type.in_(("ANALYSIS", "COMPLETED")))
        .order_by(ExecutionEvent.sequence)
    ):
        events[event_type] = {**events.get(event_type, {}), **(payload if isinstance(payload, dict) else {})}
    seconds = None
    if execution.started_at and execution.finished_at:
        seconds = max(0.0, (execution.finished_at - execution.started_at).total_seconds())
    status = str(getattr(execution.status, "value", execution.status))
    return {
        "execution_id": execution.id,
        "status": status,
        # Runs from before the worker recorded this were all written by the stand-in.
        "simulated": bool(events.get("COMPLETED", {}).get("simulated", True)),
        "model": {"name": picked["name"], "provider": picked["provider"]} if picked else None,
        "chosen_by": "you" if str(strategy or "").lower() == "manual" else "skept",
        "considered": len(ranked),
        "ranking": [{"name": c["name"], "score": round(c["score"], 3), "picked": c is picked} for c in order[:4]],
        "reasons": _reasons(picked, order) if picked else [],
        "category": events.get("ANALYSIS", {}).get("task_category"),
        "seconds": seconds,
        "cost_usd": float(execution.total_cost) if execution.total_cost is not None else None,
        "task_number": db.query(Execution.id)
        .filter(
            Execution.user_id == execution.user_id,
            Execution.status == ExecutionStatus.COMPLETED,
            Execution.id <= execution.id,
        )
        .count(),
    }
