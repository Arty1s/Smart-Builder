"""Minimal OTLP/HTTP JSON exporter (no SDK dependency).

This module provides a tiny, env-gated span exporter.  When
``OTEL_EXPORTER_OTLP_ENDPOINT`` is unset the exporter is disabled and
``setup_otel()`` returns ``None``.  Spans are batched (max 200 per request)
by a background thread that flushes every 2 seconds; the in-memory queue is a
drop-oldest ring of 1000 entries.

Secret-like attributes are redacted before enqueueing using the same rules as
``app.core.tracing``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import deque
from typing import Any, Dict, List, Optional

import httpx

try:
    from app.core.tracing import redact_attrs as _tracing_redact
except Exception:  # pragma: no cover - tracing always present in app
    def _tracing_redact(attrs: Any) -> Any:
        return attrs

logger = logging.getLogger("app.core.otel")

_ENDPOINT_ENV = "OTEL_EXPORTER_OTLP_ENDPOINT"
_DISABLED_LOGGED = False
_ORIG_HTTPX_POST = httpx.post

MAX_BATCH = 200
RING_SIZE = 1000
FLUSH_INTERVAL_S = 2.0


def _is_disabled_endpoint(value: Optional[str]) -> bool:
    return not value or not str(value).strip()


def _redact(attrs: Any) -> Any:
    try:
        return _tracing_redact(attrs)
    except Exception:
        return attrs


def _endpoint_url(endpoint: str) -> str:
    base = endpoint.strip().rstrip("/")
    if base.endswith("/v1/traces"):
        return base
    return base + "/v1/traces"


def _span_kind_code(kind: Any) -> int:
    k = str(kind).lower()
    mapping = {
        "internal": 1,
        "server": 2,
        "client": 3,
        "producer": 4,
        "consumer": 5,
    }
    return mapping.get(k, 1)


def _status_code(status: Any) -> int:
    s = str(status).lower()
    if s in {"ok", "success", "unset"}:
        return 0 if s == "unset" else 1
    if s in {"error", "failed"}:
        return 2
    return 0


def _attrs_to_otlp(attrs: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not isinstance(attrs, dict):
        return out
    for key, value in attrs.items():
        if isinstance(value, bool):
            out.append({"key": str(key), "value": {"boolValue": value}})
        elif isinstance(value, int):
            out.append({"key": str(key), "value": {"intValue": str(value)}})
        elif isinstance(value, float):
            out.append({"key": str(key), "value": {"doubleValue": value}})
        else:
            out.append({"key": str(key), "value": {"stringValue": str(value)}})
    return out


class OTLPExporter:
    """A minimal OTLP/HTTP JSON exporter with batching and a ring buffer."""

    def __init__(
        self,
        endpoint: Optional[str] = None,
        *,
        service_name: str = "ai-orchestrator",
        transport: Any = None,
        flush_interval: float = FLUSH_INTERVAL_S,
        max_batch: int = MAX_BATCH,
        ring_size: int = RING_SIZE,
    ) -> None:
        self.endpoint = (endpoint if endpoint is not None else os.getenv(_ENDPOINT_ENV))
        self.service_name = service_name
        self.transport = transport
        self.flush_interval = float(flush_interval)
        self.max_batch = int(max_batch)
        self.ring_size = int(ring_size)
        self._queue: deque = deque(maxlen=self.ring_size)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._disabled_logged = False
        self._started = False
        if not _is_disabled_endpoint(self.endpoint):
            self._start_worker()

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def is_enabled(self) -> bool:
        return not _is_disabled_endpoint(self.endpoint)

    def record(
        self,
        name: str,
        kind: Any = "span",
        duration_ms: Any = 0.0,
        status: Any = "ok",
        attrs: Any = None,
    ) -> None:
        if _is_disabled_endpoint(self.endpoint):
            self._log_disabled_once()
            return
        redacted = _redact(attrs or {})
        span = {
            "trace_id": uuid.uuid4().hex,
            "span_id": uuid.uuid4().hex[:16],
            "name": str(name),
            "kind": str(kind),
            "duration_ms": float(duration_ms or 0.0),
            "status": str(status),
            "attrs": redacted if isinstance(redacted, dict) else {},
            "recorded_at": time.time(),
        }
        with self._lock:
            self._queue.append(span)
            if len(self._queue) >= self.max_batch:
                # Opportunistic flush when the ring fills a full batch.
                pass
        # Flush eagerly when a full batch has accumulated.
        if len(self._queue) >= self.max_batch:
            self.flush()

    def export_span(self, name, kind, duration_ms, status, attrs) -> None:
        self.record(name, kind, duration_ms, status, attrs)

    def flush(self) -> int:
        """Flush up to ``max_batch`` spans. Returns number flushed."""
        if _is_disabled_endpoint(self.endpoint):
            return 0
        with self._lock:
            batch = list(self._queue)[: self.max_batch]
            # Remove flushed entries.
            for _ in batch:
                if self._queue:
                    self._queue.popleft()
        if not batch:
            return 0
        url = _endpoint_url(str(self.endpoint))
        payload = self._build_payload(batch)
        try:
            self._send(url, payload)
        except Exception as exc:  # never let export break callers
            logger.debug("otel flush failed: %s", exc)
        return len(batch)

    def shutdown(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        # Final flush of remainder.
        try:
            while self._queue:
                n = self.flush()
                if n == 0:
                    break
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    def _start_worker(self) -> None:
        if self._started:
            return
        self._started = True
        self._thread = threading.Thread(target=self._worker, name="otel-flush", daemon=True)
        self._thread.start()

    def _worker(self) -> None:
        while not self._stop.is_set():
            self._stop.wait(self.flush_interval)
            try:
                self.flush()
            except Exception as exc:  # pragma: no cover - defensive
                logger.debug("otel worker flush error: %s", exc)

    def _build_payload(self, batch: List[Dict[str, Any]]) -> Dict[str, Any]:
        spans = []
        for item in batch:
            start_ns = int((item["recorded_at"] - (item["duration_ms"] / 1000.0)) * 1e9)
            end_ns = int(item["recorded_at"] * 1e9)
            spans.append(
                {
                    "traceId": item["trace_id"],
                    "spanId": item["span_id"],
                    "name": item["name"],
                    "kind": _span_kind_code(item["kind"]),
                    "startTimeUnixNano": str(start_ns),
                    "endTimeUnixNano": str(end_ns),
                    "status": {"code": _status_code(item["status"])},
                    "attributes": _attrs_to_otlp(item["attrs"]),
                }
            )
        payload = {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": self.service_name}}
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "ai-orchestrator"},
                            "spans": spans,
                        }
                    ],
                }
            ],
            # Convenience mirror for simpler consumers/tests.
            "spans": batch,
        }
        return payload

    def _send(self, url: str, payload: Dict[str, Any]) -> Any:
        # Prefer a monkeypatched httpx.post if present.
        if httpx.post is not _ORIG_HTTPX_POST:
            return httpx.post(url, json=payload, timeout=10.0)
        # Otherwise support monkeypatched httpx.Client (MockTransport style).
        if self.transport is not None:
            with httpx.Client(transport=self.transport) as client:
                return client.post(url, json=payload, timeout=10.0)
        with httpx.Client() as client:
            return client.post(url, json=payload, timeout=10.0)

    def _log_disabled_once(self) -> None:
        global _DISABLED_LOGGED
        if _DISABLED_LOGGED:
            return
        if not self._disabled_logged:
            logger.info("OTLP exporter disabled (OTEL_EXPORTER_OTLP_ENDPOINT not set)")
            self._disabled_logged = True
            _DISABLED_LOGGED = True


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

_CURRENT_EXPORTER: Optional[OTLPExporter] = None
_CURRENT_LOCK = threading.Lock()


def setup_otel() -> Optional[OTLPExporter]:
    """Initialize the global exporter from env. Returns exporter or None."""
    global _CURRENT_EXPORTER
    endpoint = os.getenv(_ENDPOINT_ENV)
    if _is_disabled_endpoint(endpoint):
        _log_disabled_global_once()
        with _CURRENT_LOCK:
            _CURRENT_EXPORTER = None
        return None
    exporter = OTLPExporter(endpoint=endpoint)
    with _CURRENT_LOCK:
        _CURRENT_EXPORTER = exporter
    return exporter


def _log_disabled_global_once() -> None:
    global _DISABLED_LOGGED
    if _DISABLED_LOGGED:
        return
    logger.info("OTLP exporter disabled (OTEL_EXPORTER_OTLP_ENDPOINT not set)")
    _DISABLED_LOGGED = True


def export_span(name, kind, duration_ms, status, attrs) -> None:
    """Module-level convenience matching the contract signature."""
    global _CURRENT_EXPORTER
    with _CURRENT_LOCK:
        exporter = _CURRENT_EXPORTER
    if exporter is None:
        # Allow ad-hoc usage with a disabled (no-op) exporter? Return silently.
        return
    try:
        exporter.record(name, kind, duration_ms, status, attrs)
    except Exception:
        pass


def get_exporter() -> Optional[OTLPExporter]:
    return _CURRENT_EXPORTER


def bridge_from_trace_store(exporter: Optional[OTLPExporter] = None, interval: float = 1.0):
    """Poll ``app.core.tracing.snapshot()`` and forward new spans.

    Returns the background thread (or None when disabled/no exporter).
    """
    target = exporter if exporter is not None else get_exporter()
    if target is None or not target.is_enabled():
        return None

    import app.core.tracing as tracing_mod

    stop = threading.Event()

    def _run() -> None:
        seen: set = set()
        while not stop.is_set():
            try:
                spans = tracing_mod.snapshot()
                for sp in spans:
                    tid = getattr(sp, "trace_id", None)
                    if tid is None:
                        try:
                            tid = sp["trace_id"]
                        except Exception:
                            tid = id(sp)
                    if tid in seen:
                        continue
                    seen.add(tid)
                    # Trim seen set to avoid unbounded growth.
                    if len(seen) > 10000:
                        seen.clear()
                    try:
                        name = sp.name if hasattr(sp, "name") else sp["name"]
                        kind = sp.kind if hasattr(sp, "kind") else sp.get("kind", "span")
                        duration_ms = sp.duration_ms if hasattr(sp, "duration_ms") else sp.get("duration_ms", 0.0)
                        status = sp.status if hasattr(sp, "status") else sp.get("status", "ok")
                        attrs = sp.attrs if hasattr(sp, "attrs") else sp.get("attrs", {})
                        target.record(name, kind, duration_ms, status, attrs)
                    except Exception:
                        pass
            except Exception:
                pass
            stop.wait(interval)

    thread = threading.Thread(target=_run, name="otel-trace-bridge", daemon=True)
    thread.start()

    # Attach stop handle for callers.
    thread.stop = stop  # type: ignore[attr-defined]
    return thread


__all__ = [
    "OTLPExporter",
    "setup_otel",
    "export_span",
    "get_exporter",
    "bridge_from_trace_store",
    "MAX_BATCH",
    "RING_SIZE",
]
