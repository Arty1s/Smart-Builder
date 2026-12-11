"""Local-only automatic session for the single-owner development instance.

When ``DEV_AUTOLOGIN_EMAIL`` is set (and the app is NOT running in
production with ``ALLOW_DEV_DEFAULTS`` off), requests that arrive without any
credentials are transparently signed in as that user, and the standard
HttpOnly session cookies are set on the response. This removes the login step
for a locally hosted owner instance without weakening production behaviour:
in production the env var is ignored and startup already refuses dev defaults.
"""
from __future__ import annotations

import logging
import sys
from typing import Any

from fastapi import Request, Response
from sqlalchemy.orm import Session

from app.core.config import settings

logger = logging.getLogger("skept.autologin")

_SKIP_PREFIXES = ("/docs", "/openapi.json", "/redoc", "/health", "/readyz", "/metrics")

# Credential-handling endpoints must never auto-sign-in: they manage sessions
# themselves. Everything else (including /auth/me, which the frontend uses to
# bootstrap) may receive the local owner session.
_SKIP_EXACT = {
    "/auth/login",
    "/auth/register",
    "/auth/refresh",
    "/auth/logout",
    "/auth/verify-email",
    "/auth/request-password-reset",
    "/auth/reset-password",
}


def _enabled() -> bool:
    email = (getattr(settings, "DEV_AUTOLOGIN_EMAIL", "") or "").strip()
    if not email:
        return False
    if not getattr(settings, "DEV_AUTOLOGIN_ENABLED", False):
        return False
    if settings.is_production:
        return False
    # Never let the convenience session leak into an automated test run.
    if "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in __import__("os").environ:
        return False
    # Require the explicit dev opt-in so a stray env file cannot leak access.
    return bool(settings.ALLOW_DEV_DEFAULTS)


def maybe_autologin(request: Request, response: Response, db: Session) -> Any | None:
    """Return the configured dev user (issuing cookies) or ``None``.

    Never raises: any problem simply falls through to normal 401 handling.
    """
    if not _enabled():
        return None
    if request.headers.get("Authorization"):
        return None  # explicit bearer wins; do not override callers
    if request.cookies.get(settings.ACCESS_TOKEN_COOKIE):
        return None
    path = request.url.path or "/"
    if any(path.startswith(p) for p in _SKIP_PREFIXES):
        return None
    if path in _SKIP_EXACT:
        return None
    # Only browser-style navigation/API calls should be auto-signed-in.
    if request.method == "OPTIONS":
        return None

    try:
        from app.api.auth import _issue_session
        from app.models import User

        email = (getattr(settings, "DEV_AUTOLOGIN_EMAIL", "") or "").strip()
        user = db.query(User).filter(User.email == email).first()
        if user is None or not getattr(user, "is_active", True):
            return None
        _issue_session(response, db, user, request=request)
        logger.warning("DEV autologin: issued a session for %s (development only)", email)
        return user
    except Exception:  # never break the request path
        logger.exception("DEV autologin failed")
        return None
