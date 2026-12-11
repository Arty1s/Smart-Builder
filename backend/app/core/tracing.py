"""Lightweight tracing / correlation helpers.

In-memory ring buffer of recent spans with redacted attributes. Optional JSON
export via ``snapshot()``. Correlation id is reused from ``app.core.correlation``
when available.
"""
from __future__ import annotations

import copy
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

MAX_TRACES = 2000
_traces: deque = deque(maxlen=MAX_TRACES)
_lock = threading.Lock()

def _is_secret_key(key: Any) -> bool:
    k = str(key).lower()
    if any(x in k for x in ("secret", "password", "passwd", "api_key", "apikey", "authorization", "cookie", "credential", "private_key")):
        return True
    # redact token-like secret keys, but keep usage counters such as "tokens"
    if "token" in k and "tokens" not in k:
        return True
    if k in ("token", "access_token", "refresh_token", "auth_token"):
        return True
    return False


def _correlation_id() -> Optional[str]:
    try:
        from app.core.correlation import get_request_id

        return get_request_id()
    except Exception:
        return None


def redact_attrs(attrs: Any) -> Any:
    if isinstance(attrs, dict):
        out: Dict[str, Any] = {}
        for k, v in attrs.items():
            if _is_secret_key(k):
                continue
            out[k] = redact_attrs(v)
        return out
    if isinstance(attrs, list):
        return [redact_attrs(x) for x in attrs]
    if isinstance(attrs, tuple):
        return [redact_attrs(x) for x in attrs]
    return attrs


@dataclass
class TraceSpan:
    name: str
    kind: str = "span"
    started: float = field(default_factory=time.time)
    duration_ms: float = 0.0
    status: str = "ok"
    attrs: Dict[str, Any] = field(default_factory=dict)
    correlation_id: Optional[str] = None
    error: Optional[str] = None
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "name": self.name,
            "kind": self.kind,
            "started": self.started,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "attrs": redact_attrs(self.attrs),
            "correlation_id": self.correlation_id,
            "error": self.error,
        }

    def __getitem__(self, key: str) -> Any:
        data = self.to_dict()
        if key in data:
            return data[key]
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        data = self.to_dict()
        return data.get(key, default)

    def keys(self):
        return self.to_dict().keys()

    def __contains__(self, key: Any) -> bool:
        return key in self.to_dict()


class _SpanContext:
    def __init__(self, kind: str, name: str, attrs: Optional[Dict[str, Any]] = None, status: Optional[str] = None):
        self._attrs = dict(attrs or {})
        self._initial_status = status
        self.span = TraceSpan(
            name=name,
            kind=kind,
            attrs=self._attrs,
            correlation_id=_correlation_id(),
        )

    def __enter__(self) -> TraceSpan:
        self._start = time.perf_counter()
        self.span.started = time.time()
        return self.span

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.span.duration_ms = (time.perf_counter() - self._start) * 1000.0
        if exc is not None:
            self.span.status = "error"
            self.span.error = str(exc)
        elif self._initial_status is not None:
            self.span.status = self._initial_status
        # redact in place
        self.span.attrs = redact_attrs(self.span.attrs)
        with _lock:
            _traces.append(self.span)
        return False


def span(kind: str = "span", name: str = "span", attrs: Optional[Any] = None, **kwargs: Any) -> _SpanContext:
    """Context manager recording a span."""
    attrs_dict: Dict[str, Any] = {}
    if isinstance(attrs, dict):
        attrs_dict.update(attrs)
    initial_status = None
    # allow kind/name to be passed as kwargs
    if "kind" in kwargs:
        kind = kwargs.pop("kind")
    if "name" in kwargs:
        name = kwargs.pop("name")
    for k, v in list(kwargs.items()):
        if k == "attrs" and isinstance(v, dict):
            attrs_dict.update(v)
            del kwargs[k]
        elif k == "status":
            initial_status = v
            del kwargs[k]
    attrs_dict.update(kwargs)
    return _SpanContext(kind, name, attrs_dict, initial_status)


def traced(name: str, **attrs: Any) -> _SpanContext:
    return span("traced", name, attrs=attrs)


def traced_chat(model: Any, provider: Any, **attrs: Any) -> _SpanContext:
    a = {"model": model, "provider": provider}
    a.update(attrs)
    return span("chat", f"{provider}:{model}", attrs=a)


def snapshot(limit: Optional[int] = None) -> List[TraceSpan]:
    with _lock:
        items = list(_traces)
    if limit is not None:
        try:
            n = int(limit)
        except (TypeError, ValueError):
            n = None
        if n is not None and n >= 0:
            items = items[-n:]
    return [copy.copy(x) for x in items]


def clear() -> None:
    with _lock:
        _traces.clear()


def record_trace(*args: Any, **kwargs: Any) -> None:
    # compatibility: no-op-ish
    pass


__all__ = [
    "TraceSpan",
    "span",
    "traced",
    "traced_chat",
    "snapshot",
    "clear",
    "redact_attrs",
    "MAX_TRACES",
]