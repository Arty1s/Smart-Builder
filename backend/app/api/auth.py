"""Authentication endpoints with refresh rotation and cookie transport.

Response shape is unchanged for backwards compatibility: ``/auth/login`` and
``/auth/refresh`` still return ``{"access_token": ..., "token_type": "bearer"}``
for Bearer clients, while the same access JWT is also set as an HttpOnly,
Secure (in production), SameSite=Lax cookie. Refresh tokens live only in an
HttpOnly cookie (or an explicit ``refresh_token`` JSON body field for non-
browser clients) and are stored hashed, single-use, with reuse detection.

State-changing cookie-auth endpoints require the double-submit CSRF header
(``X-CSRF-Token`` matching the readable ``csrf_token`` cookie); Bearer clients
are exempt. Login/register are public and therefore do not require CSRF.
Audit calls are optional hooks: if ``app.services.audit`` is absent or fails,
authentication continues normally.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core import refresh_store
from app.core.audit_hook import (
    ACTION_LOGIN,
    ACTION_LOGIN_FAILED,
    ACTION_LOGOUT,
    ACTION_REFRESH,
    ACTION_REGISTER,
    audit_event,
)
from app.core.config import settings
from app.core.deps import (
    check_login_attempts,
    check_rate_limit,
    clear_login_failures,
    csrf_protect,
    get_current_user,
    get_db,
    record_login_failure,
)
from app.core.refresh_store import REUSE_DETECTED, RefreshTokenError
from app.core.security import (
    clear_auth_cookies,
    create_access_token,
    hash_password,
    new_csrf_token,
    set_access_cookie,
    set_csrf_cookie,
    set_refresh_cookie,
    verify_password,
)
from app.models import Entitlement, Organization, OrganizationMember, Tier, User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserRead

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_payload(user) -> dict:
    return {"org": getattr(user, "organization_id", None), "admin": bool(getattr(user, "is_admin", False))}


def _issue_session(
    response: Response,
    db: Session,
    user,
    *,
    refresh_token: str | None = None,
    csrf_token: str | None = None,
) -> str:
    """Set access + refresh cookies; return the access JWT for the body.

    ``refresh_token`` is supplied on rotation so the rotated (same-family)
    token is used instead of issuing a second, unrelated session.
    Refresh rotations reuse the existing CSRF cookie value so browser clients
    do not have to re-read it after every rotation.
    """
    token = create_access_token(user.id, extra=_token_payload(user))
    raw_refresh = refresh_token or refresh_store.issue_refresh(db, user.id)[0]
    csrf = csrf_token or new_csrf_token()
    set_access_cookie(response, token)
    set_refresh_cookie(response, raw_refresh)
    set_csrf_cookie(response, csrf)
    return token


def _make_org(db: Session, name: str, owner_id: int | None = None):
    from app.models import Organization

    slug = f"org-{name}".lower().replace(" ", "-")[:64]
    # ensure uniqueness
    base = slug
    i = 1
    while db.query(Organization).filter(Organization.slug == slug).first():
        slug = f"{base}-{i}"
        i += 1
    org = Organization(name=name, slug=slug, owner_id=owner_id, is_active=True)
    db.add(org)
    db.flush()
    return org


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        # Generic message to avoid user enumeration (SEC-013).
        raise HTTPException(status_code=400, detail="Registration unavailable for this email")

    org = None
    if payload.organization_id is not None:
        org = db.query(Organization).filter(Organization.id == payload.organization_id).first()
        if org is not None:
            # Never let an unauthenticated caller join an existing tenant by ID.
            member_count = db.query(OrganizationMember).filter(
                OrganizationMember.organization_id == org.id
            ).count()
            if member_count:
                raise HTTPException(status_code=403, detail="Organization membership requires an invitation")
    if org is None:
        org = _make_org(db, payload.email.split("@")[0] or "user")

    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        organization_id=org.id,
        is_active=True,
        is_admin=False,
    )
    db.add(user)
    try:
        db.flush()
    except Exception:
        # Concurrent duplicate registration (unique email) or org race.
        db.rollback()
        raise HTTPException(status_code=400, detail="Registration unavailable for this email")

    if org.owner_id is None:
        org.owner_id = user.id

    # membership
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))

    # default entitlement BASIC
    db.add(
        Entitlement(
            organization_id=org.id,
            user_id=user.id,
            tier=Tier.BASIC,
            allowed_modes=["SINGLE"],
            limits={},
        )
    )
    db.commit()
    db.refresh(user)
    _issue_session(response, db, user)
    audit_event(
        db,
        ACTION_REGISTER,
        user_id=user.id,
        organization_id=org.id,
        details={"email": user.email},
    )
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    # Stricter failed-login limiter: 10/min per (IP, email) by default. The
    # check is applied to failures so a correct password always lets the user
    # in (and clears the counter) instead of being locked out by an attacker
    # spamming wrong passwords for that address.
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        check_login_attempts(request, payload.email)
        record_login_failure(request, payload.email)
        audit_event(
            db,
            ACTION_LOGIN_FAILED,
            user_id=getattr(user, "id", None),
            details={"email": payload.email},
            request=request,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")
    token = _issue_session(response, db, user)
    clear_login_failures(request, payload.email)
    audit_event(
        db,
        ACTION_LOGIN,
        user_id=user.id,
        organization_id=user.organization_id,
        details={"email": user.email},
        request=request,
    )
    return TokenResponse(access_token=token)


@router.post("/refresh", response_model=TokenResponse, dependencies=[Depends(csrf_protect)])
async def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    """Rotate the refresh token (single-use); reuse revokes the whole family."""
    raw = request.cookies.get(settings.REFRESH_TOKEN_COOKIE)
    if not raw:
        try:
            body = await request.json()
            if isinstance(body, dict):
                raw = body.get("refresh_token")
        except Exception:
            raw = None
    if not raw:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token required")

    try:
        rotated = refresh_store.rotate_refresh(db, raw)
    except RefreshTokenError as exc:
        if exc.reason == REUSE_DETECTED:
            audit_event(db, ACTION_LOGIN_FAILED, details={"reason": exc.reason}, request=request)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token reuse detected; session revoked",
            )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")

    user = db.get(User, rotated.user_id)
    if user is None or not user.is_active:
        refresh_store.revoke_family_for_token(db, rotated.token)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user")
    check_rate_limit(f"refresh:{user.id}", limit=None)

    token = _issue_session(
        response,
        db,
        user,
        refresh_token=rotated.token,
        csrf_token=request.cookies.get(settings.CSRF_COOKIE),
    )
    audit_event(
        db,
        ACTION_REFRESH,
        user_id=user.id,
        organization_id=user.organization_id,
        details={"family_id": rotated.family_id},
        request=request,
    )
    return TokenResponse(access_token=token)


# NOTE (SEC-011): No password-change endpoint exists yet; session revocation on
# logout kills refresh sessions only. Access JWTs remain valid until expiry.
@router.post("/logout", dependencies=[Depends(csrf_protect)])
async def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Revoke all refresh sessions of the token owner and clear auth cookies.

    The short-lived access JWT remains valid until expiry; refresh is dead.
    """
    raw = request.cookies.get(settings.REFRESH_TOKEN_COOKIE)
    if not raw:
        try:
            body = await request.json()
            if isinstance(body, dict):
                raw = body.get("refresh_token")
        except Exception:
            raw = None
    revoked = refresh_store.revoke_user_sessions_for_token(db, raw) if raw else 0
    clear_auth_cookies(response)
    audit_event(db, ACTION_LOGOUT, details={"revoked_sessions": revoked}, request=request)
    return {"status": "ok", "revoked_sessions": revoked}


@router.get("/me", response_model=UserRead)
def me(current_user=Depends(get_current_user)):
    return current_user
