"""Email transport: Resend HTTP API (preferred) or SMTP.

Configuration is env-driven (and read from backend/.env via ``settings`` so
local development works without exporting variables):

* Resend: ``RESEND_API_KEY``, optional ``RESEND_FROM`` (or ``EMAIL_FROM``)
  and ``RESEND_REPLY_TO``.  Uses ``https://api.resend.com/emails``.
* SMTP: ``EMAIL_SMTP_HOST`` / ``EMAIL_SMTP_PORT`` / ``EMAIL_SMTP_USER`` /
  ``EMAIL_SMTP_PASS`` / ``EMAIL_SMTP_FROM`` / ``EMAIL_SMTP_STARTTLS``.
  Legacy ``SMTP_*`` aliases are accepted as a fallback.

When neither transport is configured the module is honest about it:
``send`` returns ``{"sent": False, "reason": "email transport not configured"}``
instead of pretending success.  Errors never leak the API key or password.
"""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Any, Dict, Mapping

import httpx

from app.core.config import settings

logger = logging.getLogger("app.services.email")

RESEND_API_URL = "https://api.resend.com/emails"
# Resend's shared test sender works without a verified domain (Resend only
# delivers it to the account owner's address).  Set RESEND_FROM / EMAIL_FROM
# to an address on a verified domain for arbitrary recipients.
DEFAULT_RESEND_FROM = "Skept <onboarding@resend.dev>"


def _env(name: str) -> str:
    """Read an env var, falling back to the value loaded from ``.env``.

    ``os.environ`` wins even when set to an empty string (tests use this to
    force the unconfigured path).
    """
    if name in os.environ:
        return os.environ.get(name, "").strip()
    value = getattr(settings, name, "")
    return str(value).strip() if value is not None else ""


def _first(*names: str) -> str:
    for name in names:
        value = _env(name)
        if value:
            return value
    return ""


def _dev_tokens_enabled() -> bool:
    return (
        _env("EMAIL_DEV_TOKENS_ENABLED").lower() in {"1", "true", "yes", "on"}
        or _env("EMAIL_DEV_TOKENS_IN_RESPONSE").lower() in {"1", "true", "yes", "on"}
    )


def resend_configured() -> bool:
    return bool(_env("RESEND_API_KEY"))


def _smtp_host() -> str:
    return _first("EMAIL_SMTP_HOST", "SMTP_HOST")


def configured() -> bool:
    return bool(_env("RESEND_API_KEY") or _smtp_host())


def _clean_header(value: str) -> str:
    """Strip CR/LF so caller-controlled text cannot inject email headers."""
    return " ".join(str(value).replace("\r", " ").replace("\n", " ").split())


def _resend_from() -> str:
    return _first("RESEND_FROM", "EMAIL_FROM", "EMAIL_SMTP_FROM", "SMTP_FROM") or DEFAULT_RESEND_FROM


def _send_resend(
    to: str,
    subject: str,
    body: str,
    *,
    html: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> Dict[str, Any]:
    api_key = _env("RESEND_API_KEY")
    payload: Dict[str, Any] = {
        "from": _clean_header(_resend_from()),
        "to": [to],
        "subject": _clean_header(subject),
        "text": body,
    }
    if html:
        payload["html"] = html
    reply_to = _first("RESEND_REPLY_TO", "EMAIL_REPLY_TO")
    if reply_to:
        payload["reply_to"] = reply_to
    if headers:
        # Resend expects a flat string->string map of custom headers.
        safe_headers = {_clean_header(k): _clean_header(v) for k, v in headers.items()}
        if safe_headers:
            payload["headers"] = safe_headers
    try:
        response = httpx.post(
            _env("RESEND_API_URL") or RESEND_API_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=15.0,
        )
    except Exception as exc:  # never leak secrets
        logger.warning("resend email send failed: %s", type(exc).__name__)
        return {"sent": False, "reason": "email send failed", "provider": "resend"}
    if response.status_code >= 400:
        logger.warning("resend email send failed: HTTP %s", response.status_code)
        return {"sent": False, "reason": "email send failed", "provider": "resend"}
    try:
        data = response.json()
    except Exception:
        data = {}
    message_id = data.get("id") if isinstance(data, dict) else None
    return {"sent": True, "reason": None, "provider": "resend", "id": message_id}


def _send_smtp(
    to: str,
    subject: str,
    body: str,
    *,
    html: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> Dict[str, Any]:
    host = _smtp_host()
    port_raw = _first("EMAIL_SMTP_PORT", "SMTP_PORT") or "587"
    try:
        port = int(port_raw)
    except ValueError:
        port = 587
    user = _first("EMAIL_SMTP_USER", "SMTP_USERNAME")
    password = _first("EMAIL_SMTP_PASS", "SMTP_PASSWORD")
    sender = _first("EMAIL_SMTP_FROM", "EMAIL_FROM", "SMTP_FROM") or user or f"no-reply@{host}"
    starttls_raw = _first("EMAIL_SMTP_STARTTLS", "SMTP_STARTTLS")
    use_starttls = starttls_raw.lower() not in {"0", "false", "no", "off"} if starttls_raw else True

    msg = EmailMessage()
    msg["From"] = _clean_header(sender)
    msg["To"] = to
    msg["Subject"] = _clean_header(subject)
    for name, value in (headers or {}).items():
        msg[_clean_header(name)] = _clean_header(value)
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
        return {"sent": True, "reason": None, "provider": "smtp"}
    except Exception as exc:  # never leak secrets
        logger.warning("email send failed: %s", type(exc).__name__)
        return {"sent": False, "reason": "email send failed", "provider": "smtp"}


def send(
    to: str, subject: str, body: str, *, html: str | None = None, headers: Mapping[str, str] | None = None
) -> Dict[str, Any]:
    """Send one email, with an optional HTML version. Returns a small status dict."""
    if not configured():
        # Unconfigured: never pretend. In dev, optionally log the message/link.
        if settings.ALLOW_DEV_DEFAULTS and _dev_tokens_enabled():
            logger.warning("DEV EMAIL (not sent) to=%s subject=%s body=%s", to, subject, body)
        return {"sent": False, "reason": "email transport not configured"}

    if _env("RESEND_API_KEY"):
        result = _send_resend(to, subject, body, html=html, headers=headers)
        if result.get("sent") or not _smtp_host():
            return result
        # Resend failed but SMTP is also configured: try the fallback transport.
        logger.warning("resend failed; falling back to SMTP")

    if _smtp_host():
        return _send_smtp(to, subject, body, html=html, headers=headers)

    return {"sent": False, "reason": "email send failed", "provider": "resend"}


def verification_body(token: str, link: str | None = None) -> str:
    """Plain-text verification email body. Token line is kept for paste flows."""
    lines = ["Confirm your email address for Skept.", ""]
    if link:
        lines += [f"Open this link to verify your email: {link}", ""]
    lines += [
        f"Your verification token: {token}",
        "",
        "If you didn't create a Skept account, you can ignore this email.",
    ]
    return "\n".join(lines) + "\n"


def verification_link(frontend_url: str, token: str) -> str:
    base = (frontend_url or "").strip().rstrip("/") or "http://localhost:3000"
    return f"{base}/verify-email#token={token}"


__all__ = [
    "configured",
    "resend_configured",
    "send",
    "verification_body",
    "verification_link",
]
