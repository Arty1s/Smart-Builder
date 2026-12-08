"""Defense-in-depth redaction for application logs.

Secrets must never be logged. ``install_log_redaction()`` wraps the stdlib
``LogRecord`` factory so that Authorization headers, Set-Cookie headers and
token/password assignments are masked regardless of which handler or
formatter is configured later (including ``logging.basicConfig`` in main.py).

This module is deliberately dependency-free and idempotent: importing it from
``app.core.config`` is safe and does not alter application behavior.
"""
from __future__ import annotations

import logging
import re
from typing import Any

_MASK = "***REDACTED***"

_PATTERNS = (
    re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer\s+)?)\S+"),
    re.compile(r"(?i)(set-cookie\s*:\s*)[^\r\n]+"),
    re.compile(r"(?i)\b(access_token|refresh_token|csrf_token|api[_-]?key|password|secret)\b\s*[:=]\s*[\"']?[^\s,;&}\"']+"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
)

_installed = False
_original_factory = None


def redact_text(value: Any) -> Any:
    """Mask secret-looking substrings in a string; other values pass through."""
    if not isinstance(value, str):
        return value
    out = value
    for pattern in _PATTERNS:
        if pattern.groups:
            out = pattern.sub(lambda m: m.group(1) + _MASK, out)
        else:
            out = pattern.sub(_MASK, out)
    return out


def _redact_args(args: Any) -> Any:
    if isinstance(args, tuple):
        return tuple(redact_text(a) for a in args)
    if isinstance(args, dict):
        return {k: redact_text(v) for k, v in args.items()}
    return redact_text(args)


def _redacting_factory(name, level, fn, lno, msg, args, exc_info, func=None, sinfo=None, **kwargs):
    record = _original_factory(name, level, fn, lno, msg, args, exc_info, func, sinfo, **kwargs)
    record.msg = redact_text(record.msg)
    record.args = _redact_args(record.args)
    return record


class RedactingFilter(logging.Filter):
    """Optional handler-level filter for coordinators wiring custom handlers."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_text(record.msg)
        record.args = _redact_args(record.args)
        return True


def install_log_redaction() -> None:
    """Install the redacting LogRecord factory exactly once."""
    global _installed, _original_factory
    if _installed:
        return
    _original_factory = logging.getLogRecordFactory()
    logging.setLogRecordFactory(_redacting_factory)
    _installed = True
