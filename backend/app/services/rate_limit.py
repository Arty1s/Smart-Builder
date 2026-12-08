"""Rate limiting backend: Redis INCR+EXPIRE with in-memory fallback.

Redis is an optional dependency. When the ``redis`` module is unavailable or
the configured server is unreachable, the limiter falls back to an in-process
sliding window and logs a single warning. ``get_backend()`` reports which
backend is active (``"redis"`` or ``"memory"``).
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import defaultdict, deque
from typing import Any, Optional

try:  # optional dependency
    import redis as _redis_lib
except Exception:  # pragma: no cover - redis may be absent
    _redis_lib = None

from app.core.config import settings

logger = logging.getLogger("app.services.rate_limit")

_BACKEND = "memory"
_backend_lock = threading.RLock()
_redis_client: Any = None
_redis_checked = False
_fallback_logged = False

_memory_buckets: dict[str, deque] = defaultdict(deque)
_memory_lock = threading.Lock()


def get_backend() -> str:
    return _BACKEND


def _log_fallback_once(reason: str) -> None:
    global _fallback_logged, _BACKEND
    with _backend_lock:
        if not _fallback_logged:
            logger.warning("rate limiter using in-memory fallback: %s", reason)
            _fallback_logged = True
        _BACKEND = "memory"


def _try_redis() -> Any:
    global _redis_client, _redis_checked, _BACKEND
    if _redis_checked:
        return _redis_client
    with _backend_lock:
        if _redis_checked:
            return _redis_client
        _redis_checked = True
        if _redis_lib is None:
            _log_fallback_once("redis module not available")
            return None
        try:
            url = getattr(settings, "REDIS_URL", None) or "redis://localhost:6379/0"
            client = _redis_lib.from_url(url, socket_connect_timeout=1, socket_timeout=1)
            client.ping()
            _redis_client = client
            _BACKEND = "redis"
            return client
        except Exception as exc:
            _log_fallback_once(f"redis unreachable: {exc}")
            _redis_client = None
            return None


def reset_backend_state() -> None:
    """Clear cached redis availability (tests / reloads)."""
    global _redis_client, _redis_checked, _BACKEND
    with _backend_lock:
        _redis_client = None
        _redis_checked = False
        _BACKEND = "memory"


def redis_health() -> str:
    """Return ``ok``/``unavailable``/``disabled`` for optional redis checks."""
    client = _try_redis()
    if _redis_lib is None:
        return "disabled"
    if client is None:
        return "unavailable"
    try:
        client.ping()
        return "ok"
    except Exception:
        return "unavailable"


def reset_rate_limits() -> None:
    """Clear limiter state (tests / configuration reloads)."""
    with _memory_lock:
        _memory_buckets.clear()
    # Allow redis availability to be re-evaluated after a reset (tests).
    reset_backend_state()


def check_rate_limit(key: str, limit: int | None = None, window_seconds: int = 60) -> None:
    """Raise 429 (+ Retry-After) when ``key`` exceeds its sliding window."""
    from fastapi import HTTPException

    effective = settings.rate_limit_per_min if limit is None else max(0, int(limit))
    if effective <= 0:
        return
    client = _try_redis()
    if client is not None:
        now = time.time()
        try:
            bucket = int(now // window_seconds) if window_seconds > 0 else int(now)
            rkey = f"rl:{key}:{bucket}"
            count = client.incr(rkey)
            if count == 1:
                try:
                    client.expire(rkey, max(1, int(window_seconds)))
                except Exception:
                    pass
            if count > effective:
                retry = max(1, int(window_seconds - (now % window_seconds)) if window_seconds > 0 else 1)
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded",
                    headers={"Retry-After": str(retry)},
                )
            return
        except HTTPException:
            raise
        except Exception as exc:
            _log_fallback_once(f"redis error: {exc}")
            # fall through to memory fallback
    nowm = time.monotonic()
    with _memory_lock:
        bucket = _memory_buckets[key]
        while bucket and nowm - bucket[0] >= window_seconds:
            bucket.popleft()
        if len(bucket) >= effective:
            retry = max(1, math.ceil(window_seconds - (nowm - bucket[0])))
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(retry)},
            )
        bucket.append(nowm)


# alias
rate_limit = check_rate_limit