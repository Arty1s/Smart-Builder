"""Operational endpoints: metrics and readiness.

No secrets or user content are exposed here.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Dict

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_admin

logger = logging.getLogger("app.api.ops")

router = APIRouter(tags=["ops"])

_COUNTER_NAMES = [
    "requests_total",
    "provider_failures_total",
    "routing_decisions_total",
    "budget_failures_total",
    "escalation_total",
]
_GAUGE_NAMES = ["queue_depth", "worker_up"]

_counters: Dict[str, int] = {name: 0 for name in _COUNTER_NAMES}
_gauges: Dict[str, Any] = {name: 0 for name in _GAUGE_NAMES}
_lock = threading.Lock()


def _ensure_counter(name: str) -> None:
    if name not in _counters:
        _counters[name] = 0


def _ensure_gauge(name: str) -> None:
    if name not in _gauges:
        _gauges[name] = 0


def inc_counter(name: str, amount: int = 1) -> None:
    with _lock:
        _ensure_counter(name)
        _counters[name] += int(amount)


def increment(name: str, amount: int = 1) -> None:
    inc_counter(name, amount)


def increment_counter(name: str, amount: int = 1) -> None:
    inc_counter(name, amount)


def set_gauge(name: str, value: Any) -> None:
    with _lock:
        _ensure_gauge(name)
        _gauges[name] = value


def record_request() -> None:
    inc_counter("requests_total", 1)


def reset_metrics() -> None:
    with _lock:
        for k in list(_counters):
            _counters[k] = 0
        for k in list(_gauges):
            _gauges[k] = 0


def _storage_health() -> dict:
    try:
        from app.services import storage as _storage

        return _storage.get_storage().health()
    except Exception as exc:
        return {"backend": "unknown", "ok": False, "detail": str(exc)}


def _traces_count() -> int:
    try:
        from app.core import tracing as _tracing

        return len(_tracing.snapshot())
    except Exception:
        return 0


def _traces_list(limit: int = 200) -> list:
    try:
        from app.core import tracing as _tracing

        out = []
        for t in _tracing.snapshot(limit=limit):
            to_dict = getattr(t, "to_dict", None)
            out.append(to_dict() if callable(to_dict) else dict(t))
        return out
    except Exception:
        return []


def get_metrics() -> dict:
    with _lock:
        counters = dict(_counters)
        gauges = dict(_gauges)
    try:
        from app.services.rate_limit import get_backend

        rl_backend = get_backend()
    except Exception:
        rl_backend = "memory"
    payload: dict[str, Any] = {
        "counters": counters,
        "gauges": gauges,
        "ratelimit_backend": rl_backend,
        "storage": _storage_health(),
        "traces_count": _traces_count(),
    }
    # Flat aliases for compatibility with simpler consumers/tests.
    for k, v in counters.items():
        payload[k] = v
    for k, v in gauges.items():
        payload[k] = v
    return payload


def _rate_limit_backend() -> str:
    try:
        from app.services.rate_limit import get_backend

        return get_backend()
    except Exception:
        return "memory"


@router.get("/metrics")
def metrics() -> dict:
    return get_metrics()


@router.get("/metrics/traces")
def metrics_traces(limit: int = 200) -> dict:
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = 200
    lim = max(1, min(lim, 2000))
    traces = _traces_list(lim)
    return {"traces": traces, "count": len(traces)}


@router.get("/metrics/providers")
def metrics_providers() -> dict:
    try:
        from app.core import tracing as _tracing

        snaps = _tracing.snapshot()
    except Exception:
        snaps = []
    providers: dict[str, Any] = {}
    for t in snaps:
        td = t.to_dict() if hasattr(t, "to_dict") else (dict(t) if isinstance(t, dict) else {})
        attrs = td.get("attrs") or {}
        provider = attrs.get("provider")
        if not provider:
            continue
        provider = str(provider)
        entry = providers.setdefault(
            provider,
            {
                "provider": provider,
                "count": 0,
                "calls": 0,
                "requests": 0,
                "failures": 0,
                "errors": 0,
                "total_duration_ms": 0.0,
                "avg_duration_ms": 0.0,
                "avg_latency_ms": 0.0,
            },
        )
        entry["count"] += 1
        entry["calls"] += 1
        entry["requests"] += 1
        if str(td.get("status")) not in ("ok", "success", "healthy"):
            entry["failures"] += 1
            entry["errors"] += 1
        dur = float(td.get("duration_ms") or 0.0)
        entry["total_duration_ms"] += dur
    for entry in providers.values():
        c = entry["count"] or 1
        entry["avg_duration_ms"] = entry["total_duration_ms"] / c
        entry["avg_latency_ms"] = entry["avg_duration_ms"]
    return {"providers": providers}


def _readyz_payload(db: Session) -> tuple[int, dict]:
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.exception("Database readiness check failed: %s", exc)
        db_status = "error"

    redis_status = "skipped"
    try:
        from app.services.rate_limit import redis_health

        redis_status = redis_health()
    except Exception as exc:
        logger.exception("Redis health check failed: %s", exc)
        redis_status = "error"

    status_code = 200
    if db_status != "ok":
        status_code = 503
    # Redis is optional: only fail readiness if it is configured AND unhealthy.
    # A disabled/unavailable (not configured) backend does not block readiness.
    if redis_status not in ("skipped", "disabled", "unavailable", "ok"):
        status_code = 503

    overall = "ok" if status_code == 200 else "degraded"
    payload = {
        "status": overall,
        "db": db_status,
        "redis": redis_status,
    }
    return status_code, payload


@router.get("/system-load")
def system_load(db: Session = Depends(get_db), admin=Depends(require_admin)) -> dict:
    """Live per-model/per-provider load snapshot used by routing.

    Counts only -- no tenant, user, prompt, or credential data is exposed.
    V4-008: operational data requires an authenticated admin.
    """
    try:
        from app.services.system_load import global_counts, load_config, snapshot_from_db

        cfg = load_config()
        snaps = snapshot_from_db(db)
        providers: dict[Any, dict[str, Any]] = {}
        for snap in snaps.values():
            pid = snap.get("provider_id")
            entry = providers.setdefault(
                pid,
                {
                    "provider_id": pid,
                    "in_flight": 0,
                    "queued": 0,
                    "recent_rpm": 0,
                    "models": 0,
                },
            )
            entry["in_flight"] = max(entry["in_flight"], int(snap.get("provider_in_flight") or 0))
            entry["queued"] += int(snap.get("queued") or 0)
            entry["recent_rpm"] += int(snap.get("recent_rpm") or 0)
            entry["models"] += 1
        return {
            "enabled": bool(cfg.get("enabled", True)),
            "config": {
                "max_inflight_per_model": cfg.get("max_inflight_per_model"),
                "max_inflight_per_provider": cfg.get("max_inflight_per_provider"),
                "max_rpm_per_model": cfg.get("max_rpm_per_model"),
                "window_s": cfg.get("window_s"),
            },
            **global_counts(db),
            "models": sorted(snaps.values(), key=lambda s: (s.get("load_score") is None, s.get("load_score") or 0.0)),
            "providers": sorted(
                providers.values(), key=lambda p: (p.get("provider_id") is None, p.get("provider_id"))
            ),
        }
    except Exception as exc:
        logger.exception("system-load snapshot failed: %s", exc)
        return {
            "enabled": False,
            "models": [],
            "providers": [],
            "pending_executions": 0,
            "running_executions": 0,
            "queued_tasks": 0,
            "in_flight_tasks": 0,
            "workers_alive": 0,
        }


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)):
    status_code, payload = _readyz_payload(db)
    if status_code != 200:
        return JSONResponse(status_code=status_code, content=payload)
    return payload