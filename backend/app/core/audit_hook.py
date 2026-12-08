"""Optional, non-fatal bridge to Beam-Audit's ``app.services.audit.log_event``.

Security-critical handlers call ``audit_event`` at well-defined hook points.
If the audit service is absent, raises, or uses a different signature, the
request still succeeds — auditing must never break authentication or admin
operations. Sensitive keys are redacted before they leave this module.
"""
from __future__ import annotations

import inspect
from typing import Any

from app.core.security import redact_dict

# Canonical action identifiers (see app/services/audit.py, owned by Beam-Audit).
ACTION_LOGIN = "auth.login"
ACTION_LOGIN_FAILED = "auth.failure"
ACTION_LOGOUT = "auth.logout"
ACTION_REFRESH = "auth.refresh"
ACTION_REGISTER = "auth.register"
ACTION_ENTITLEMENT = "admin.entitlement_change"
ACTION_LIMITS = "admin.limit_change"


def audit_event(
    db: Any,
    action: str,
    *,
    user_id: Any = None,
    organization_id: Any = None,
    details: dict | None = None,
    resource_type: str | None = None,
    resource_id: Any = None,
    request: Any = None,
) -> None:
    """Best-effort audit write; no exception ever propagates to the caller."""
    try:
        from app.services.audit import log_event  # type: ignore
    except Exception:
        return
    try:
        params = inspect.signature(log_event).parameters
        accepts_extra = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        kwargs: dict[str, Any] = {}

        def put(*names: str, value: Any) -> None:
            for name in names:
                if name in params or accepts_extra:
                    kwargs[name] = value
                    return

        put("actor_user_id", "user_id", value=user_id)
        put("org_id", "organization_id", value=organization_id)
        put("action", value=action)
        put("resource_type", value=resource_type)
        put("resource_id", value=resource_id)
        put("metadata", "details", value=redact_dict(details or {}))
        put("ip_address", value=(request.client.host if request is not None and request.client else None))
        if not accepts_extra:
            kwargs = {k: v for k, v in kwargs.items() if k in params}
        log_event(db, **kwargs)
    except Exception:
        pass
