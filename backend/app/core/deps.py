from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Any, Callable, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decode_access_token
from app.db import SessionLocal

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


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload = decode_access_token(credentials.credentials)
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = _load_user(db, payload.get("sub"))
    if user is None or not getattr(user, "is_active", True):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user")
    return user


def require_admin(user=Depends(get_current_user)):
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required")
    return user


def require_active(user=Depends(get_current_user)):
    if not getattr(user, "is_active", True):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")
    return user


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


# Aliases for compatibility with different naming conventions.
tenant_scope = apply_tenant_scope
scope_to_tenant = apply_tenant_scope
tenant_scoping = apply_tenant_scope


# In-memory rate limiter stub
_rate_buckets: dict[str, deque] = defaultdict(deque)


def check_rate_limit(key: str, limit: int | None = None, window_seconds: int = 60) -> None:
    if limit is None:
        limit = settings.RATE_LIMIT_PER_MINUTE
    now = time.time()
    bucket = _rate_buckets[key]
    while bucket and now - bucket[0] > window_seconds:
        bucket.popleft()
    if len(bucket) >= limit:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded")
    bucket.append(now)


def rate_limit_dependency(key_func: Callable[[Any], str] | None = None):
    def dep(user=Depends(get_current_user)):
        key = key_func(user) if key_func else f"user:{getattr(user, 'id', 'anon')}"
        check_rate_limit(key)
        return user

    return dep

# alias
rate_limit = check_rate_limit
