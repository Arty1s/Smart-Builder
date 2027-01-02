"""Verification/reset mailer used by the auth endpoints.

Delegates to :mod:`app.services.email`, so it uses Resend when
``RESEND_API_KEY`` is configured and SMTP otherwise (``EMAIL_SMTP_HOST`` or
legacy ``SMTP_HOST``).  The return shape is kept stable for callers/tests:
``{"status": "sent" | "not_sent", "sent": bool, "reason": ...}``.

When no transport is configured, ``send`` does not raise; it returns
``status="not_sent"`` and logs a warning without the message body or token.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger("app.services.mailer")


def send(to: str, subject: str, body: str) -> Dict[str, Any]:
    from app.services import email as email_service

    result = email_service.send(to=to, subject=subject, body=body)
    if result.get("sent"):
        out: Dict[str, Any] = {"status": "sent", "sent": True, "reason": None}
        if result.get("provider"):
            out["provider"] = result["provider"]
        if result.get("id"):
            out["id"] = result["id"]
        return out

    reason = result.get("reason") or "email send failed"
    if reason == "email transport not configured":
        reason = "smtp not configured"
    logger.warning("mailer not sent: %s", reason)
    return {"status": "not_sent", "sent": False, "reason": reason}


__all__ = ["send"]
