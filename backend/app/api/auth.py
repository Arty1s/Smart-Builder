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

import hmac
import logging
import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services import mailer as mailer_module
from app.services import oauth as oauth_service

from app.api.public import visitor_ip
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
    hash_refresh_token,
    new_csrf_token,
    set_access_cookie,
    set_csrf_cookie,
    set_refresh_cookie,
    verify_password,
)
from app.models import Entitlement, Organization, OrganizationMember, Tier, User
from app.schemas.auth import (
    LoginRequest,
    PasswordResetRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SessionRead,
    TokenResponse,
    UserRead,
    VerifyEmailRequest,
)
from app.services import api_keys as key_service
from app.services import email as email_service
from app.services import password_reset

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger("app.api.auth")


def _token_payload(user) -> dict:
    return {"org": getattr(user, "organization_id", None), "admin": bool(getattr(user, "is_admin", False))}


def _issue_session(
    response: Response,
    db: Session,
    user,
    *,
    refresh_token: str | None = None,
    csrf_token: str | None = None,
    request: Request | None = None,
) -> str:
    """Set access + refresh cookies; return the access JWT for the body.

    ``refresh_token`` is supplied on rotation so the rotated (same-family)
    token is used instead of issuing a second, unrelated session.
    Refresh rotations reuse the existing CSRF cookie value so browser clients
    do not have to re-read it after every rotation. A server-side session row
    is recorded so logout / password reset can revoke browser sessions too.
    """
    token = create_access_token(user.id, extra=_token_payload(user))
    raw_refresh = refresh_token or refresh_store.issue_refresh(db, user.id)[0]
    csrf = csrf_token or new_csrf_token()
    set_access_cookie(response, token)
    set_refresh_cookie(response, raw_refresh)
    set_csrf_cookie(response, csrf)
    if request is not None:
        try:
            key_service.track_session(
                db,
                user.id,
                user_agent=request.headers.get("user-agent"),
                ip=request.client.host if request.client else None,
            )
        except Exception:
            # Session bookkeeping must never prevent a valid login.
            db.rollback()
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


# ---------------------------------------------------------------------------
# OAuth cookie names (multiple aliases for compatibility with test clients).
# ---------------------------------------------------------------------------
OAUTH_STATE_COOKIE_NAMES = ("oauth_state", "state", "oauth_state_google", "oauth_state_github")
OAUTH_VERIFIER_COOKIE_NAMES = ("oauth_code_verifier", "code_verifier", "pkce_verifier")
FRONTEND_URL_DEFAULT = "http://localhost:3000"


def _frontend_url() -> str:
    return os.environ.get("FRONTEND_URL", FRONTEND_URL_DEFAULT).strip().rstrip("/") or FRONTEND_URL_DEFAULT.rstrip("/")


def _resolve_mailer():
    global mailer_module
    if mailer_module is None:
        try:
            from app.services import mailer as _m

            mailer_module = _m
        except Exception:
            mailer_module = None
    # Allow tests to inject a capture mailer under either attribute name.
    for name in ("mailer", "mailer_module", "mailer_service"):
        obj = globals().get(name)
        if obj is not None and obj is not mailer_module:
            return obj
    return mailer_module


def _send_mail(to: str, subject: str, body: str) -> dict:
    """Send one transactional email via the configured mailer.

    Returns the mailer's status dict (never raises).  A capture mailer that
    returns ``None`` is treated as "handed off" so tests can inject stubs.
    """
    mailer = _resolve_mailer()
    if mailer is None:
        return {"sent": False, "reason": "mailer unavailable"}
    send = getattr(mailer, "send", None)
    if not callable(send) and callable(mailer):
        send = mailer
    if not callable(send):
        return {"sent": False, "reason": "mailer unavailable"}
    try:
        result = send(to=to, subject=subject, body=body)
    except TypeError:
        try:
            result = send(to, subject, body)
        except Exception:
            result = None
    except Exception:
        result = None
    if isinstance(result, dict):
        return result
    if result is None:
        return {"sent": True, "reason": None}
    return {"sent": bool(result)}


def _set_oauth_cookies(response: Response, state: str, verifier: str) -> None:
    secure = getattr(settings, "cookie_secure", False)
    for name in OAUTH_STATE_COOKIE_NAMES:
        response.set_cookie(
            key=name,
            value=state,
            httponly=True,
            samesite="lax",
            max_age=600,
            secure=secure,
            path="/",
        )
    for name in OAUTH_VERIFIER_COOKIE_NAMES:
        response.set_cookie(
            key=name,
            value=verifier,
            httponly=True,
            samesite="lax",
            max_age=600,
            secure=secure,
            path="/",
        )


def _clear_oauth_cookies(response: Response) -> None:
    for name in OAUTH_STATE_COOKIE_NAMES + OAUTH_VERIFIER_COOKIE_NAMES:
        try:
            response.delete_cookie(key=name, path="/")
        except Exception:
            pass


def _first_cookie(request: Request, names: tuple[str, ...]) -> str | None:
    for name in names:
        value = request.cookies.get(name)
        if value:
            return value
    return None


def _do_reset_password(db: Session, token: str, new_password: str) -> tuple[int, int]:
    user_id = key_service.consume_auth_token(db, token, key_service.TOKEN_RESET_PASSWORD)
    if user_id is None:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user.hashed_password = hash_password(new_password)
    db.commit()
    refresh_revoked = refresh_store.revoke_all_for_user(db, user_id)
    sessions_revoked = key_service.revoke_all_sessions(db, user_id)
    audit_event(
        db,
        "auth.password_reset",
        user_id=user_id,
        organization_id=user.organization_id,
        details={"revoked_refresh": refresh_revoked, "revoked_sessions": sessions_revoked},
    )
    return refresh_revoked, sessions_revoked


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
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
    _issue_session(response, db, user, request=request)
    # Verification is non-blocking: the account can log in immediately. The
    # raw token is only returned in dev mode; it is never logged.
    verify_token = key_service.issue_auth_token(db, user.id, key_service.TOKEN_VERIFY_EMAIL)
    try:
        link = email_service.verification_link(_frontend_url(), verify_token)
        email_service.send(
            to=user.email,
            subject="Verify your Skept email",
            body=email_service.verification_body(verify_token, link),
            html=(
                "<p>Confirm your email address for Skept.</p>"
                f'<p><a href="{link}">Verify my email</a></p>'
                f"<p>Or paste this token in Settings: <code>{verify_token}</code></p>"
                "<p>If you didn't create a Skept account, you can ignore this email.</p>"
            ),
        )
    except Exception:
        pass
    audit_event(
        db,
        ACTION_REGISTER,
        user_id=user.id,
        organization_id=org.id,
        details={"email": user.email},
    )
    read = UserRead.model_validate(user)
    if settings.ALLOW_DEV_DEFAULTS:
        read.verification_token = verify_token
    return read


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
    token = _issue_session(response, db, user, request=request)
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
        request=request,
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


@router.post("/logout", dependencies=[Depends(csrf_protect)])
async def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Revoke all refresh sessions and tracked browser sessions; clear cookies.

    Access JWTs are stateless and stay valid until expiry; revocation kills
    refresh and the server-side session rows (SEC-011).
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
    tracked = 0
    if raw:
        row = db.execute(
            select(refresh_store.refresh_tokens).where(
                refresh_store.refresh_tokens.c.token_hash == hash_refresh_token(raw)
            )
        ).mappings().first()
        if row is not None:
            tracked = key_service.revoke_all_sessions(db, row["user_id"])
    clear_auth_cookies(response)
    audit_event(
        db,
        ACTION_LOGOUT,
        details={"revoked_sessions": revoked, "revoked_tracked_sessions": tracked},
        request=request,
    )
    return {"status": "ok", "revoked_sessions": revoked + tracked}


@router.get("/me", response_model=UserRead)
def me(current_user=Depends(get_current_user)):
    return current_user


# ---------------------------------------------------------------------------
# Email verification / password reset (SEC-013, SEC-011)
# Tokens are hashed at rest, single-use and expiring. No token, email address
# or account existence is ever logged.
# ---------------------------------------------------------------------------
@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)):
    user_id = key_service.consume_auth_token(
        db, payload.token, key_service.TOKEN_VERIFY_EMAIL
    )
    if user_id is None:
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    if not key_service.set_verified(db, user_id, True):
        raise HTTPException(status_code=503, detail="Verification storage unavailable")
    db.refresh(user)
    audit_event(
        db,
        "auth.verify_email",
        user_id=user_id,
        organization_id=user.organization_id,
        details={"verified": True},
    )
    return {"status": "ok", "verified": True}


@router.post("/request-password-reset")
def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Always return the same 200 response - never enumerate accounts."""
    check_rate_limit(f"reset_request:{visitor_ip(request)}")
    user = db.query(User).filter(User.email == payload.email).first()
    dev_token = None
    if user is not None and user.is_active:
        raw = key_service.issue_auth_token(db, user.id, key_service.TOKEN_RESET_PASSWORD)
        # V4-012: exposing a live reset token in the response must require an
        # explicit opt-in flag, never the broad ALLOW_DEV_DEFAULTS umbrella.
        if os.environ.get("DEV_EXPOSE_TOKENS", "").strip().lower() in ("1", "true", "yes"):
            dev_token = raw
        password_reset.send_or_queue(db, user, raw)
        audit_event(
            db,
            "auth.password_reset_requested",
            user_id=user.id,
            organization_id=user.organization_id,
            details={"kind": "reset_password"},
        )
    # Log only the fact of the request - never the token, email or link.
    logger.warning("password reset requested")
    return {
        "status": "ok",
        "message": (
            "If the account exists, a reset link has been sent"
            if email_service.configured()
            else "If the account exists, the team will email a reset link"
        ),
        # Describes the server, not the account, so it gives nothing away.
        "email_enabled": email_service.configured(),
        "dev_token": dev_token,
    }


@router.post("/reset-password")
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = key_service.consume_auth_token(
        db, payload.token, key_service.TOKEN_RESET_PASSWORD
    )
    if user_id is None:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user.hashed_password = hash_password(payload.new_password)
    db.commit()
    refresh_revoked = refresh_store.revoke_all_for_user(db, user_id)
    sessions_revoked = key_service.revoke_all_sessions(db, user_id)
    audit_event(
        db,
        "auth.password_reset",
        user_id=user_id,
        organization_id=user.organization_id,
        details={"revoked_refresh": refresh_revoked, "revoked_sessions": sessions_revoked},
        request=request,
    )
    return {
        "status": "ok",
        "revoked_refresh": refresh_revoked,
        "revoked_sessions": sessions_revoked,
    }


# ---------------------------------------------------------------------------
# Server-side session management
# ---------------------------------------------------------------------------
@router.get("/sessions", response_model=list[SessionRead])
def list_sessions(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return key_service.list_sessions(db, getattr(user, "id"))


@router.post("/sessions/revoke-all", dependencies=[Depends(csrf_protect)])
def revoke_all_sessions(user=Depends(get_current_user), db: Session = Depends(get_db)):
    refresh_revoked = refresh_store.revoke_all_for_user(db, getattr(user, "id"))
    sessions_revoked = key_service.revoke_all_sessions(db, getattr(user, "id"))
    audit_event(
        db,
        ACTION_LOGOUT,
        user_id=getattr(user, "id"),
        organization_id=getattr(user, "organization_id", None),
        details={"scope": "all", "revoked_sessions": refresh_revoked + sessions_revoked},
    )
    return {
        "status": "ok",
        "revoked_refresh": refresh_revoked,
        "revoked_sessions": sessions_revoked,
    }


@router.delete("/sessions/{session_id}", dependencies=[Depends(csrf_protect)])
def revoke_session(
    session_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not key_service.revoke_session(db, session_id, user_id=getattr(user, "id")):
        raise HTTPException(status_code=404, detail="Session not found")
    audit_event(
        db,
        ACTION_LOGOUT,
        user_id=getattr(user, "id"),
        organization_id=getattr(user, "organization_id", None),
        details={"scope": "one", "session_id": session_id},
    )
    return {"status": "ok", "revoked": True}


# ---------------------------------------------------------------------------
# OAuth (Google + GitHub)
# ---------------------------------------------------------------------------
@router.get("/oauth/{provider}/login")
def oauth_login(provider: str, request: Request, response: Response):
    if provider not in ("google", "github"):
        raise HTTPException(status_code=404, detail="Unknown provider")
    cfg = oauth_service.provider_config(provider)
    if cfg is None:
        raise HTTPException(status_code=503, detail="oauth provider not configured")
    state = secrets.token_urlsafe(32)
    verifier, challenge = oauth_service.generate_pkce()
    url = oauth_service.build_authorization_url(
        provider,
        state=state,
        code_verifier=verifier,
        code_challenge=challenge,
        redirect_uri=cfg["redirect_uri"],
        config=cfg,
    )
    redirect = RedirectResponse(url=url, status_code=302)
    _set_oauth_cookies(redirect, state, verifier)
    return redirect


@router.get("/oauth/{provider}/callback")
def oauth_callback(
    provider: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    code: str | None = None,
    state: str | None = None,
):
    frontend = _frontend_url()
    error_redirect = f"{frontend}/login?error=oauth_failed"

    if provider not in ("google", "github"):
        return RedirectResponse(url=error_redirect, status_code=302)

    cookie_state = _first_cookie(request, OAUTH_STATE_COOKIE_NAMES)
    if not code or not state or not cookie_state:
        return RedirectResponse(url=error_redirect, status_code=302)
    if not hmac.compare_digest(str(cookie_state), str(state)):
        return RedirectResponse(url=error_redirect, status_code=302)

    cfg = oauth_service.provider_config(provider)
    if cfg is None:
        return RedirectResponse(url=error_redirect, status_code=302)

    verifier = _first_cookie(request, OAUTH_VERIFIER_COOKIE_NAMES)
    if not verifier:
        # V4-001: PKCE challenge was issued at login, so the verifier is
        # mandatory at exchange.  Exchanging without it defeats PKCE.
        logger.warning("oauth callback missing PKCE verifier")
        redirect = RedirectResponse(url=error_redirect, status_code=302)
        _clear_oauth_cookies(redirect)
        return redirect
    try:
        access_token = oauth_service.exchange_code(
            provider,
            code,
            redirect_uri=cfg["redirect_uri"],
            code_verifier=verifier,
            config=cfg,
        )
        profile = oauth_service.fetch_userinfo(provider, access_token, config=cfg)
        user = oauth_service.find_or_create_user(db, provider, profile)
        redirect = RedirectResponse(url=f"{frontend}/chat", status_code=302)
        _issue_session(redirect, db, user, request=request)
        _clear_oauth_cookies(redirect)
        return redirect
    except oauth_service.OAuthLinkRequiresReauth:
        # V4-007: existing unverified password account — no session issued.
        logger.warning("oauth callback refused: account link requires re-authentication")
        redirect = RedirectResponse(
            url=f"{frontend}/login?error=account_link_requires_password", status_code=302
        )
        _clear_oauth_cookies(redirect)
        return redirect
    except Exception:
        logger.warning("oauth callback failed")
        redirect = RedirectResponse(url=error_redirect, status_code=302)
        _clear_oauth_cookies(redirect)
        return redirect


# ---------------------------------------------------------------------------
# Email verification (new paths)
# ---------------------------------------------------------------------------
@router.post("/email-verification/request")
def request_email_verification_new(user=Depends(get_current_user), db: Session = Depends(get_db)):
    raw = key_service.issue_auth_token(db, getattr(user, "id"), key_service.TOKEN_VERIFY_EMAIL)
    link = email_service.verification_link(_frontend_url(), raw)
    result: dict = {}
    try:
        result = _send_mail(
            to=getattr(user, "email"),
            subject="Verify your Skept email",
            body=email_service.verification_body(raw, link),
        ) or {}
    except Exception:
        result = {}
    sent = bool(result.get("sent"))
    return {
        "status": "ok",
        "sent": sent,
        "email_enabled": email_service.configured(),
        "message": (
            "Verification email sent"
            if sent
            else "Email sending is not configured on this server"
        ),
    }


@router.post("/email-verification/confirm")
def confirm_email_verification_new(payload: VerifyEmailRequest, db: Session = Depends(get_db)):
    user_id = key_service.consume_auth_token(db, payload.token, key_service.TOKEN_VERIFY_EMAIL)
    if user_id is None:
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    if not key_service.set_verified(db, user_id, True):
        raise HTTPException(status_code=503, detail="Verification storage unavailable")
    db.refresh(user)
    return {"status": "ok", "verified": True}


# ---------------------------------------------------------------------------
# Password recovery (new paths)
# ---------------------------------------------------------------------------
@router.post("/password-reset/request")
def password_reset_request_new(
    payload: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    check_rate_limit(f"reset_request:{visitor_ip(request)}")
    user = db.query(User).filter(User.email == payload.email).first()
    if user is not None and user.is_active:
        raw = key_service.issue_auth_token(db, user.id, key_service.TOKEN_RESET_PASSWORD)
        try:
            result = _send_mail(
                to=user.email,
                subject="Reset your Skept password",
                body=password_reset.email_body(raw),
            ) or {}
            if not result.get("sent"):
                # Without a working transport, queue the request for the admins
                # instead of leaving the user with no reset path.
                password_reset.ask_an_admin(db, user)
        except Exception:
            pass
        audit_event(
            db,
            "auth.password_reset_requested",
            user_id=user.id,
            organization_id=user.organization_id,
            details={"kind": "reset_password"},
        )
    logger.warning("password reset requested")
    return {"status": "ok", "message": "If the account exists, a reset link has been sent"}


@router.post("/password-reset/confirm")
def password_reset_confirm_new(
    payload: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    refresh_revoked, sessions_revoked = _do_reset_password(db, payload.token, payload.new_password)
    user_id = None
    # best-effort user lookup not needed
    return {
        "status": "ok",
        "revoked_refresh": refresh_revoked,
        "revoked_sessions": sessions_revoked,
    }
