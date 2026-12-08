from __future__ import annotations

import logging
from enum import Enum
from typing import Any

from app.models import AuditLog

logger = logging.getLogger(__name__)


class AuditAction(str, Enum):
    """Canonical audit action identifiers."""

    AUTH_LOGIN = "auth.login"
    AUTH_LOGOUT = "auth.logout"
    AUTH_REFRESH = "auth.refresh"
    AUTH_FAILURE = "auth.failure"

    PROVIDER_CREATE = "provider.create"
    PROVIDER_UPDATE = "provider.update"
    PROVIDER_DELETE = "provider.delete"
    PROVIDER_TEST = "provider.test"

    CREDENTIAL_UPDATE = "credential.update"

    ORG_MEMBER_ADD = "org.member_add"
    ORG_MEMBER_REMOVE = "org.member_remove"

    EXECUTION_CREATE = "execution.create"
    EXECUTION_CANCEL = "execution.cancel"

    ADMIN_ENTITLEMENT_CHANGE = "admin.entitlement_change"
    ADMIN_LIMIT_CHANGE = "admin.limit_change"

    SECURITY_RATE_LIMITED = "security.rate_limited"


# Backwards/alternative names for compatibility with callers and tests.
ACTIONS = AuditAction
AuditActions = AuditAction
Actions = AuditAction
Action = AuditAction


_SENSITIVE_SUBSTRINGS = ("key", "token", "secret", "password", "authorization")


def _is_sensitive_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    low = key.lower().replace("-", "_")
    return any(s in low for s in _SENSITIVE_SUBSTRINGS)


def redact_metadata(metadata: Any) -> Any:
    """Return a copy of ``metadata`` with sensitive keys dropped.

    Keys whose (case-insensitive) name contains any of ``key``, ``token``,
    ``secret``, ``password`` or ``authorization`` are removed entirely,
    including in nested dicts/lists. The input is never mutated.
    """
    if isinstance(metadata, dict):
        out: dict[Any, Any] = {}
        for k, v in metadata.items():
            if _is_sensitive_key(k):
                continue
            out[k] = redact_metadata(v)
        return out
    if isinstance(metadata, list):
        return [redact_metadata(item) for item in metadata]
    if isinstance(metadata, tuple):
        return [redact_metadata(item) for item in metadata]
    return metadata


def _open_session(db_or_sessionfactory: Any) -> tuple[Any, bool]:
    """Return (session, created_by_us)."""
    if hasattr(db_or_sessionfactory, "add") and hasattr(db_or_sessionfactory, "commit"):
        return db_or_sessionfactory, False
    if callable(db_or_sessionfactory):
        sess = db_or_sessionfactory()
        return sess, True
    if hasattr(db_or_sessionfactory, "connect"):
        from sqlalchemy.orm import sessionmaker

        sf = sessionmaker(bind=db_or_sessionfactory)
        return sf(), True
    raise TypeError("db_or_sessionfactory must be a Session or a callable returning one")


def log_event(
    db_or_sessionfactory: Any,
    *,
    actor_user_id: Any = None,
    org_id: Any = None,
    action: Any,
    resource_type: Any = None,
    resource_id: Any = None,
    metadata: Any = None,
    ip_address: Any = None,
    **_extra: Any,
) -> None:
    """Persist an audit log row. Never raises."""
    try:
        action_value = getattr(action, "value", action)
        action_value = str(action_value)

        session, created = _open_session(db_or_sessionfactory)
        try:
            row = AuditLog(
                organization_id=org_id,
                user_id=actor_user_id,
                action=action_value,
                resource_type=resource_type,
                resource_id=None if resource_id is None else str(resource_id),
                details=redact_metadata(metadata) if metadata is not None else None,
                ip_address=ip_address,
            )
            session.add(row)
            session.commit()
        finally:
            if created:
                try:
                    session.close()
                except Exception:
                    pass
    except Exception as exc:
        try:
            logger.warning("audit log_event failed: %s", exc)
        except Exception:
            pass