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

from app.core.deps import get_db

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
    if redis_status not in ("skipped", "disabled", "ok"):
        status_code = 503

    overall = "ok" if status_code == 200 else "degraded"
    payload = {
        "status": overall,
        "db": db_status,
        "redis": redis_status,
    }
    return status_code, payload


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)):
    status_code, payload = _readyz_payload(db)
    if status_code != 200:
        return JSONResponse(status_code=status_code, content=payload)
    return payload