"""Shared auth, rate-limit, CSRF and tenant-ownership dependencies.

Cookie + Bearer transport
--------------------------
``get_current_user`` accepts either ``Authorization: Bearer <jwt>`` (kept for
tests, workers and existing clients) or the HttpOnly access-token cookie set
by ``/auth/login``, ``/auth/register`` and ``/auth/refresh``. Bearer wins when
both are present. Cookie auth is active by default in production; in dev it
is opt-in via ``COOKIE_AUTH_ENABLED=true`` so legacy clients (which expect a
request without a Bearer header to be anonymous) keep working.

CSRF (double-submit)
--------------------
``csrf_protect`` is a dependency for state-changing routes that may be called
with cookie auth. It requires header ``X-CSRF-Token`` to equal the non-HttpOnly
``csrf_token`` cookie (constant-time comparison). Requests carrying a Bearer
token are exempt because cookies are not their credential; requests without
any auth cookie (public login/register) are also exempt. Routers that mutate
state and are reachable by browser cookie clients should add
``Depends(csrf_protect)`` to their mutation endpoints.

Rate limiting
-------------
In-memory sliding window keyed by user + route path (``RATE_LIMIT_PER_MIN``,
default 120, 0 disables) and a stricter failed-login limiter keyed by
(client IP, email) (``LOGIN_RATE_LIMIT_PER_MIN``, default 10). Both emit 429
with a ``Retry-After`` header. State is process-local by design for the MVP;
a shared store (Redis) is the production scale-out follow-up.

Ownership helpers
-----------------
``get_user_orgs``, ``assert_org_access``, ``resolve_resource_org`` and
``org_scoped_query`` are the server-side primitives for the tenant rule:
never trust a client-supplied org_id; resolve it from the DB and verify
membership. Direct-ID access must first resolve the ownership chain
(execution -> project -> org, message -> conversation -> project -> org, etc.).
Admin access stays tenant-scoped unless ``ADMIN_CROSS_ORG_ACCESS=true``.
"""
from __future__ import annotations

import math
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any, Callable, Optional

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decode_access_token
from app.db import SessionLocal
from app.services.rate_limit import (
    check_rate_limit as _rl_check_rate_limit,
    reset_rate_limits as _rl_reset_rate_limits,
    get_backend as get_rate_limit_backend,
    redis_health as rate_limit_redis_health,
    _memory_buckets as _rate_buckets,
    _memory_lock as _rate_lock,
)

bearer_scheme = HTTPBearer(auto_error=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _load_user(db: Session, user_id: Any):
    from app.models import User

    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    return db.get(User, uid)


def _token_from_request(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        if token:
            return token
    if not settings.cookie_auth_enabled:
        return None
    return request.cookies.get(settings.ACCESS_TOKEN_COOKIE)


def get_current_user(request: Request, response: Response, db: Session = Depends(get_db)):
    token = _token_from_request(request)
    if not token:
        # Local owner instance: transparently issue a session instead of 401.
        auto = None
        try:
            from app.core.autologin import maybe_autologin

            auto = maybe_autologin(request, response, db)
        except Exception:
            auto = None
        if auto is not None:
            check_rate_limit(f"user:{getattr(auto, 'id', 'anon')}:{request.url.path}")
            return auto
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload = decode_access_token(token)
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = _load_user(db, payload.get("sub"))
    if user is None or not getattr(user, "is_active", True):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user")
    check_rate_limit(f"user:{getattr(user, 'id', 'anon')}:{request.url.path}")
    return user


def require_admin(user=Depends(get_current_user)):
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required")
    return user


def require_active(user=Depends(get_current_user)):
    if not getattr(user, "is_active", True):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")
    return user


# ---------------------------------------------------------------------------
# CSRF (double-submit cookie)
# ---------------------------------------------------------------------------
def csrf_protect(request: Request) -> None:
    """Reject cookie-auth mutations without a matching double-submit header."""
    if not settings.CSRF_ENABLED:
        return
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return  # Bearer clients are not vulnerable to cross-site cookie CSRF.
    has_cookie = bool(
        request.cookies.get(settings.ACCESS_TOKEN_COOKIE)
        or request.cookies.get(settings.REFRESH_TOKEN_COOKIE)
    )
    if not has_cookie:
        return  # Public endpoints (login/register) have no ambient credential.
    cookie_value = request.cookies.get(settings.CSRF_COOKIE)
    header_value = request.headers.get(settings.CSRF_HEADER)
    if not cookie_value or not header_value or not secrets.compare_digest(cookie_value, header_value):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token mismatch")
    return None


# ---------------------------------------------------------------------------
# Rate limiting (in-memory sliding window)
# ---------------------------------------------------------------------------
# Redis-backed limiter (in-memory fallback) — implementation in app.services.rate_limit.
# _rate_buckets/_rate_lock are the memory store imported above.
check_rate_limit = _rl_check_rate_limit


def reset_rate_limits() -> None:
    """Clear limiter state (tests / configuration reloads)."""
    _rl_reset_rate_limits()


def rate_limit_dependency(
    key_func: Callable[[Any], str] | None = None,
    limit: int | None = None,
    window_seconds: int = 60,
):
    """Build a dependency limiting by user + path (or a custom key function)."""

    def dep(request: Request, user=Depends(get_current_user)):
        key = key_func(user) if key_func else f"user:{getattr(user, 'id', 'anon')}:{request.url.path}"
        check_rate_limit(key, limit=limit, window_seconds=window_seconds)
        return user

    return dep


# alias
rate_limit = check_rate_limit


def client_ip(request: Request) -> str:
    """Best-effort client identifier; proxy headers are not trusted by default."""
    return request.client.host if request.client else "unknown"


def login_bucket_key(request: Request, email: str) -> str:
    return f"login:{client_ip(request)}:{str(email).lower()}"


def check_login_attempts(request: Request, email: str) -> None:
    """Block login attempts after too many recent *failed* logins.

    Read-only check: only ``record_login_failure`` appends to the bucket, so a
    single failed attempt counts exactly once.
    """
    limit = settings.login_rate_limit_per_min
    if limit <= 0:
        return
    key = login_bucket_key(request, email)
    now = time.monotonic()
    with _rate_lock:
        bucket = _rate_buckets[key]
        while bucket and now - bucket[0] >= 60:
            bucket.popleft()
        if len(bucket) >= limit:
            retry = max(1, math.ceil(60 - (now - bucket[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts",
                headers={"Retry-After": str(retry)},
            )


def record_login_failure(request: Request, email: str) -> None:
    """Count a failed login. Unlike check_login_attempts this never raises."""
    limit = settings.login_rate_limit_per_min
    if limit <= 0:
        return
    key = login_bucket_key(request, email)
    now = time.monotonic()
    with _rate_lock:
        bucket = _rate_buckets[key]
        while bucket and now - bucket[0] >= 60:
            bucket.popleft()
        bucket.append(now)


def clear_login_failures(request: Request, email: str) -> None:
    """A successful login clears the brute-force counter for that identity."""
    with _rate_lock:
        _rate_buckets.pop(login_bucket_key(request, email), None)


# ---------------------------------------------------------------------------
# Tenant ownership helpers
# ---------------------------------------------------------------------------
def get_user_orgs(db: Session, user: Any) -> list[int]:
    """All organization IDs the user belongs to (membership, primary org, ownership)."""
    if user is None:
        return []
    orgs: set[int] = set()
    uid = getattr(user, "id", None)
    if uid is not None:
        try:
            from app.models import Organization, OrganizationMember

            for row in db.execute(
                select(OrganizationMember.organization_id).where(OrganizationMember.user_id == int(uid))
            ).scalars().all():
                if row is not None:
                    orgs.add(int(row))
            for row in db.execute(
                select(Organization.id).where(Organization.owner_id == int(uid))
            ).scalars().all():
                if row is not None:
                    orgs.add(int(row))
        except (TypeError, ValueError):
            pass
    primary = getattr(user, "organization_id", None)
    if primary is not None:
        try:
            orgs.add(int(primary))
        except (TypeError, ValueError):
            pass
    return sorted(orgs)


def assert_org_access(db: Session, user: Any, resource_org_id: Any) -> int:
    """Verify the caller may access a resource owned by ``resource_org_id``.

    Raises 404 (not 403) to avoid leaking existence of foreign resources.
    Unknown/unowned resources are denied by default. Cross-org admin access
    requires the explicit ``ADMIN_CROSS_ORG_ACCESS`` flag.
    """
    if resource_org_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
    try:
        org_id = int(resource_org_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
    if org_id in get_user_orgs(db, user):
        return org_id
    if settings.ADMIN_CROSS_ORG_ACCESS and getattr(user, "is_admin", False):
        return org_id
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")


def require_org_member(org_id: int, *, allow_superadmin: bool = False):
    """Dependency factory: caller must be a member of ``org_id``.

    ``allow_superadmin=True`` additionally admits admins, and only when
    ``ADMIN_CROSS_ORG_ACCESS`` is enabled — the default is deny.
    """

    def dep(user=Depends(get_current_user), db: Session = Depends(get_db)):
        try:
            target = int(org_id)
        except (TypeError, ValueError):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
        if target not in get_user_orgs(db, user):
            if not (
                allow_superadmin
                and settings.ADMIN_CROSS_ORG_ACCESS
                and getattr(user, "is_admin", False)
            ):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")
        return user

    return dep


_FK_PARENT_MODEL = {
    "project_id": "Project",
    "conversation_id": "Conversation",
    "workspace_id": "Workspace",
    "execution_id": "Execution",
    "provider_id": "Provider",
    "model_id": "Model",
}


def resolve_resource_org(db: Session, resource: Any, *, max_depth: int = 5) -> int | None:
    """Resolve a resource's org via organization_id or its ownership chain.

    Follows project_id / conversation_id / workspace_id / execution_id /
    provider_id / model_id links, with a depth cap and cycle guard. Returns
    None when no owner can be established (callers must then deny access).
    """
    if resource is None or max_depth <= 0:
        return None
    org_id = getattr(resource, "organization_id", None)
    if org_id is None and isinstance(resource, dict):
        org_id = resource.get("organization_id")
    if org_id is not None:
        try:
            return int(org_id)
        except (TypeError, ValueError):
            return None
    from app import models

    for fk, model_name in _FK_PARENT_MODEL.items():
        parent_id = getattr(resource, fk, None)
        if parent_id is None and isinstance(resource, dict):
            parent_id = resource.get(fk)
        if parent_id is None:
            continue
        model_cls = getattr(models, model_name, None)
        if model_cls is None:
            continue
        parent = db.get(model_cls, parent_id)
        if parent is not None:
            return resolve_resource_org(db, parent, max_depth=max_depth - 1)
    return None


def assert_resource_access(db: Session, user: Any, resource: Any) -> int:
    """Resolve a row's ownership chain and assert the caller can access it."""
    return assert_org_access(db, user, resolve_resource_org(db, resource))


def resolve_execution_org(db: Session, execution_id: int) -> int | None:
    """execution -> project/conversation -> organization."""
    from app.models import Execution

    execution = db.get(Execution, execution_id)
    return resolve_resource_org(db, execution)


def get_project_org(db: Session, project_id: int) -> int | None:
    from app.models import Project

    return resolve_resource_org(db, db.get(Project, project_id))


def get_conversation_org(db: Session, conversation_id: int) -> int | None:
    from app.models import Conversation

    return resolve_resource_org(db, db.get(Conversation, conversation_id))


def get_message_org(db: Session, message_id: int) -> int | None:
    from app.models import Message

    return resolve_resource_org(db, db.get(Message, message_id))


def org_scoped_query(db: Session, model: Any, user: Any, *, org_id: int | None = None):
    """Query filtered to the caller's orgs (or one asserted org)."""
    query = db.query(model)
    if org_id is not None:
        allowed = assert_org_access(db, user, org_id)
        return query.filter(model.organization_id == allowed)
    orgs = get_user_orgs(db, user)
    if hasattr(model, "organization_id"):
        return query.filter(model.organization_id.in_(orgs)) if orgs else query.filter(False)
    return query


# ---------------------------------------------------------------------------
# Tenant-scoping compatibility aliases (legacy routers rely on these)
# ---------------------------------------------------------------------------
def tenant_scope_filter(model: Any, user: Any):
    """Return a (column, value) pair for tenant scoping, or None."""
    if user is None:
        return None
    org_id = getattr(user, "organization_id", None)
    if org_id is None:
        return None
    if not hasattr(model, "organization_id"):
        return None
    return org_id


def apply_tenant_scope(query, model: Any, user: Any):
    org_id = getattr(user, "organization_id", None) if user is not None else None
    if org_id is not None and hasattr(model, "organization_id"):
        query = query.filter(model.organization_id == org_id)
    # User-level scoping for resources that have user_id but no org? keep org primary.
    return query


def get_org_id(user: Any) -> Optional[int]:
    return getattr(user, "organization_id", None)


tenant_scope = apply_tenant_scope
scope_to_tenant = apply_tenant_scope
tenant_scoping = apply_tenant_scope
