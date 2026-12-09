"""Centralized CSRF enforcement for cookie-authenticated mutating requests.

This middleware enforces the double-submit CSRF check (``X-CSRF-Token`` header
must match the non-HttpOnly ``csrf_token`` cookie) for *all* state-changing
requests (POST/PUT/PATCH/DELETE) that carry an ambient auth cookie. Requests
authenticated via a Bearer token are exempt, as are requests with no auth
cookie (public login/register).

The coordinator wires this into the application via ``setup_csrf(app)``.
"""
from __future__ import annotations

import logging
import secrets

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import settings

logger = logging.getLogger("app.core.csrf_middleware")

_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Credential-issuing endpoints must stay reachable without a prior CSRF token:
# the login/register payload itself is the credential (login-CSRF is mitigated
# by the failed-login rate limiter, not by double-submit).
_CSRF_EXEMPT_PATHS = frozenset({"/auth/login", "/auth/register"})


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if settings.CSRF_ENABLED and request.method in _MUTATING_METHODS:
            if request.url.path in _CSRF_EXEMPT_PATHS:
                return await call_next(request)
            auth_header = request.headers.get("Authorization", "")
            if not auth_header.lower().startswith("bearer "):
                has_cookie = bool(
                    request.cookies.get(settings.ACCESS_TOKEN_COOKIE)
                    or request.cookies.get(settings.REFRESH_TOKEN_COOKIE)
                )
                if has_cookie:
                    cookie_value = request.cookies.get(settings.CSRF_COOKIE)
                    header_value = request.headers.get(settings.CSRF_HEADER)
                    if not cookie_value or not header_value or not secrets.compare_digest(
                        cookie_value, header_value
                    ):
                        return JSONResponse(
                            status_code=403,
                            content={"detail": "CSRF token mismatch"},
                        )
        return await call_next(request)


def setup_csrf(app: FastAPI) -> None:
    """Register :class:`CSRFMiddleware` on ``app``."""
    app.add_middleware(CSRFMiddleware)