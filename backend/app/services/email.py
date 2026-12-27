"""Minimal SMTP email transport.

Configuration is entirely env-driven.  When no SMTP host is configured the
transport is honest about it: ``send`` returns ``{"sent": False,
"reason": "email transport not configured"}`` instead of pretending success.
"""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Any, Dict, Mapping

from app.core.config import settings

logger = logging.getLogger("app.services.email")


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def _dev_tokens_enabled() -> bool:
    return _env("EMAIL_DEV_TOKENS_IN_RESPONSE").lower() in {"1", "true", "yes", "on"}


def configured() -> bool:
    return bool(_env("EMAIL_SMTP_HOST"))


def send(
    to: str, subject: str, body: str, *, html: str | None = None, headers: Mapping[str, str] | None = None
) -> Dict[str, Any]:
    """Send one email, with an optional HTML version. Returns a small status dict."""
    host = _env("EMAIL_SMTP_HOST")
    if not host:
        # Unconfigured: never pretend. In dev, optionally log the message/link.
        if settings.ALLOW_DEV_DEFAULTS and _dev_tokens_enabled():
            logger.warning("DEV EMAIL (not sent) to=%s subject=%s body=%s", to, subject, body)
        return {"sent": False, "reason": "email transport not configured"}

    port_raw = _env("EMAIL_SMTP_PORT") or "587"
    try:
        port = int(port_raw)
    except ValueError:
        port = 587
    user = _env("EMAIL_SMTP_USER")
    password = _env("EMAIL_SMTP_PASS")
    sender = _env("EMAIL_SMTP_FROM") or user or f"no-reply@{host}"
    use_starttls = _env("EMAIL_SMTP_STARTTLS").lower() not in {"0", "false", "no", "off"}

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    for name, value in (headers or {}).items():
        msg[name] = value
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")

    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            if use_starttls:
                server.starttls()
            if user:
                server.login(user, password)
            server.send_message(msg)
        return {"sent": True, "reason": None}
    except Exception as exc:  # never leak secrets
        logger.warning("email send failed: %s", type(exc).__name__)
        return {"sent": False, "reason": "email send failed"}


__all__ = ["configured", "send"]
