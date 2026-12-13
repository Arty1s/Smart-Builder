"""SMTP mailer (env-gated on SMTP_* variables).

When SMTP is not configured, ``send`` does not raise; it returns a status
dict with ``status="not_sent"`` and logs a warning without the message body
or any token.
"""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Any, Dict

logger = logging.getLogger("app.services.mailer")


def _env(name: str) -> str:
    value = os.environ.get(name)
    if value is None:
        return ""
    return str(value).strip()


def send(to: str, subject: str, body: str) -> Dict[str, Any]:
    host = _env("SMTP_HOST")
    if not host:
        logger.warning("mailer not configured: email not sent")
        return {"status": "not_sent", "sent": False, "reason": "smtp not configured"}

    port_raw = _env("SMTP_PORT") or "587"
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        port = 587
    username = _env("SMTP_USERNAME")
    password = _env("SMTP_PASSWORD")
    sender = _env("SMTP_FROM") or username or f"no-reply@{host}"
    use_starttls = _env("SMTP_STARTTLS").lower() not in {"0", "false", "no", "off"} if _env("SMTP_STARTTLS") else True

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            if use_starttls:
                server.starttls()
            if username:
                server.login(username, password)
            server.send_message(msg)
        return {"status": "sent", "sent": True, "reason": None}
    except Exception as exc:  # never leak secrets
        logger.warning("mailer send failed: %s", type(exc).__name__)
        return {"status": "not_sent", "sent": False, "reason": "email send failed"}


__all__ = ["send"]