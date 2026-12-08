from __future__ import annotations

import logging
from typing import Callable

from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger("app.audit.middleware")

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class AuditLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response: Response = await call_next(request)
        try:
            method = request.method
            path = request.url.path
            status = getattr(response, "status_code", None)
            is_auth_failure = status in (401, 403)
            is_admin_write = path.startswith("/admin") and method in _WRITE_METHODS
            if is_auth_failure or is_admin_write:
                logger.warning(
                    "audit method=%s path=%s status=%s", method, path, status
                )
        except Exception as exc:  # pragma: no cover
            logger.debug("audit middleware logging failed: %s", exc)
        return response


def setup_audit_logging(app: FastAPI) -> None:
    """Register :class:`AuditLoggingMiddleware` on ``app``."""
    app.add_middleware(AuditLoggingMiddleware)


def wire_audit_points() -> None:
    """Documentation hook for audit wiring.

    One-line hookup (coordinator, in ``backend/app/main.py``)::

        from app.services.audit_middleware import setup_audit_logging
        setup_audit_logging(app)

    Per-router call examples (import ``log_event``)::

        from app.services.audit import log_event, redact_metadata, ACTIONS as AuditAction

        # auth failure (e.g. in app/api/auth.py)
        log_event(db, actor_user_id=None, org_id=None,
                  action=AuditAction.AUTH_FAILURE, resource_type="auth",
                  resource_id=None, metadata={"method": request.method, "path": request.url.path})

        # provider create (app/api/providers.py)
        log_event(db, actor_user_id=user.id, org_id=org_id,
                  action=AuditAction.PROVIDER_CREATE, resource_type="provider",
                  resource_id=provider.id, metadata={"name": provider.name})

        # credential update
        log_event(db, actor_user_id=user.id, org_id=org_id,
                  action=AuditAction.CREDENTIAL_UPDATE, resource_type="credential",
                  resource_id=provider.id, metadata=redact_metadata(payload))

        # org member add/remove
        log_event(db, actor_user_id=admin.id, org_id=org_id,
                  action=AuditAction.ORG_MEMBER_ADD, resource_type="organization_member",
                  resource_id=member.id, metadata={"role": role})

        # execution create/cancel
        log_event(db, actor_user_id=user.id, org_id=org_id,
                  action=AuditAction.EXECUTION_CREATE, resource_type="execution",
                  resource_id=execution.id, metadata={})

        # admin entitlement/limit changes
        log_event(db, actor_user_id=admin.id, org_id=org_id,
                  action=AuditAction.ADMIN_ENTITLEMENT_CHANGE, resource_type="entitlement",
                  resource_id=entitlement.id, metadata={"tier": tier})

        # security rate limited
        log_event(db, actor_user_id=user.id, org_id=org_id,
                  action=AuditAction.SECURITY_RATE_LIMITED, resource_type="route",
                  resource_id=None, metadata={"path": request.url.path})
    """
    return None