"""Correlation ID middleware and request-scoped context propagation.

Assigns (or propagates inbound) ``X-Request-ID`` values, stores them in a
contextvar so downstream code/logs can reference them, and echoes the value on
the response. Request/response bodies and tokens are never logged here.
"""
from __future__ import annotations

import logging
import uuid
from contextvars import ContextVar
from typing import Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

REQUEST_ID_HEADER = "X-Request-ID"
_ALT_HEADERS = ("X-Correlation-ID", "X-Request-Id")

request_id_var: ContextVar[Optional[str]] = ContextVar("request_id", default=None)


def get_request_id() -> Optional[str]:
    return request_id_var.get()


class _CorrelationLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        rid = request_id_var.get()
        record.request_id = rid if rid is not None else "-"
        return True


def install_correlation_logging() -> None:
    """Attach a filter exposing ``request_id`` on every log record."""
    root = logging.getLogger()
    filt = _CorrelationLogFilter()
    if not any(isinstance(f, _CorrelationLogFilter) for f in root.filters):
        root.addFilter(filt)
    for handler in root.handlers:
        if not any(isinstance(f, _CorrelationLogFilter) for f in handler.filters):
            handler.addFilter(filt)


install_correlation_logging()


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        rid = None
        for h in (REQUEST_ID_HEADER,) + _ALT_HEADERS:
            val = request.headers.get(h)
            if val:
                rid = val
                break
        if not rid:
            rid = str(uuid.uuid4())
        token = request_id_var.set(rid)
        try:
            response = await call_next(request)
        except Exception:
            request_id_var.reset(token)
            raise
        request_id_var.reset(token)
        response.headers[REQUEST_ID_HEADER] = rid
        # Best-effort metrics bump (never break request handling).
        try:
            from app.api import ops as _ops

            _ops.inc_counter("requests_total", 1)
        except Exception:
            pass
        return response


def setup_correlation(app) -> None:
    """Register :class:`CorrelationIdMiddleware` on ``app``."""
    app.add_middleware(CorrelationIdMiddleware)