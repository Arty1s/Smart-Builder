"""OAuth provider helpers (Google + GitHub).

This module is intentionally network-free by default: HTTP calls go through the
module-level ``http_post`` / ``http_get`` seams so tests can inject fixtures.
Configuration is read from the environment at call time.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import inspect
import json
import logging
import os
import secrets
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Table, UniqueConstraint, select, insert
from sqlalchemy.orm import Session

from app.models import Base, User

logger = logging.getLogger("app.services.oauth")


class OAuthLinkRequiresReauth(Exception):
    """Provider-verified email matches an existing password account that was
    never verified (V4-007): auto-linking would let a provider account take
    over the local account without password re-authentication.  The caller
    must re-authenticate before linking."""

# ---------------------------------------------------------------------------
# Module-level transport seams (tests inject fixtures here).
# ---------------------------------------------------------------------------


def http_post(url, data=None, headers=None, params=None, timeout=30):
    """Default POST transport (urllib). Tests override this symbol."""
    payload = None
    if data is not None:
        if isinstance(data, (dict, list, tuple)):
            payload = urllib.parse.urlencode(
                {k: ("" if v is None else v) for k, v in (data.items() if isinstance(data, dict) else enumerate(data))}
            ).encode("utf-8")
        elif isinstance(data, str):
            payload = data.encode("utf-8")
        elif isinstance(data, (bytes, bytearray)):
            payload = bytes(data)
        else:
            payload = str(data).encode("utf-8")
    req_headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    if isinstance(headers, dict):
        req_headers.update(headers)
    req = urllib.request.Request(str(url), data=payload, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            text = raw.decode("utf-8", errors="replace")
            try:
                body = json.loads(text) if text else {}
            except (ValueError, json.JSONDecodeError):
                body = {"_text": text}
            return getattr(resp, "status", 200), body, text
    except urllib.error.HTTPError as exc:
        raw = exc.read() if hasattr(exc, "read") else b""
        text = raw.decode("utf-8", errors="replace")
        try:
            body = json.loads(text) if text else {}
        except (ValueError, json.JSONDecodeError):
            body = {"_text": text}
        return getattr(exc, "code", 500), body, text
    except Exception:
        logger.warning("oauth http_post failed")
        return 0, {}, ""


def http_get(url, headers=None, params=None, timeout=30):
    """Default GET transport (urllib). Tests override this symbol."""
    full_url = str(url)
    if params and isinstance(params, dict):
        full_url = full_url + ("&" if "?" in full_url else "?") + urllib.parse.urlencode(params)
    req_headers = {"Accept": "application/json"}
    if isinstance(headers, dict):
        req_headers.update(headers)
    req = urllib.request.Request(full_url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            text = raw.decode("utf-8", errors="replace")
            try:
                body = json.loads(text) if text else {}
            except (ValueError, json.JSONDecodeError):
                body = {"_text": text}
            return getattr(resp, "status", 200), body, text
    except urllib.error.HTTPError as exc:
        raw = exc.read() if hasattr(exc, "read") else b""
        text = raw.decode("utf-8", errors="replace")
        try:
            body = json.loads(text) if text else {}
        except (ValueError, json.JSONDecodeError):
            body = {"_text": text}
        return getattr(exc, "code", 500), body, text
    except Exception:
        logger.warning("oauth http_get failed")
        return 0, {}, ""


def _invoke_http(func: Callable, url: str, *, data=None, headers=None, params=None) -> Any:
    """Call a transport seam tolerantly across common fake signatures."""
    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        try:
            return func(url, data, headers)
        except Exception:
            return func(url)

    params_list = list(sig.parameters.values())
    names = [p.name for p in params_list]
    has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params_list)
    has_varpos = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params_list)

    # Map url.
    url_candidates = ("url", "uri", "endpoint", "href")
    url_param = next((c for c in url_candidates if c in names), None)

    # Map data.
    data_candidates = ("data", "payload", "json", "body", "form", "params_data", "values")
    data_param = next((c for c in data_candidates if c in names), None)

    # headers
    headers_param = "headers" if "headers" in names else None
    params_param = "params" if "params" in names else None

    kwargs: dict[str, Any] = {}
    args: list[Any] = []

    if url_param:
        kwargs[url_param] = url
    else:
        # First positional parameter.
        if names:
            kwargs[names[0]] = url
        else:
            args.append(url)

    if data is not None:
        if data_param:
            kwargs[data_param] = data
        elif has_varpos:
            args.append(data)
    if headers is not None:
        if headers_param:
            kwargs[headers_param] = headers
        elif has_varpos:
            args.append(headers)
    if params is not None and params_param:
        kwargs[params_param] = params

    # timeout (only if accepted)
    if "timeout" in names:
        kwargs["timeout"] = 30

    # If nothing mapped but varpos, fall back to positional.
    if not kwargs and has_varpos:
        args = [url]
        if data is not None:
            args.append(data)
        if headers is not None:
            args.append(headers)
        return func(*args)

    try:
        return func(*args, **kwargs)
    except TypeError:
        # Last resort positional.
        try:
            return func(url, data, headers)
        except Exception:
            return func(url)


def _parse_response(result: Any) -> tuple[int, dict, str]:
    """Normalize a transport result into (status, body_dict, text)."""
    if result is None:
        return 200, {}, ""
    if isinstance(result, tuple):
        if len(result) == 1:
            return _parse_response(result[0])
        if len(result) == 2:
            status, body = result
            if isinstance(body, (dict, list)):
                return int(status) if status is not None else 200, body, ""
            # (status, text)
            text = str(body)
            try:
                parsed = json.loads(text) if text else {}
            except (ValueError, json.JSONDecodeError):
                parsed = {}
            return int(status) if status is not None else 200, parsed, text
        if len(result) >= 3:
            status, body, text = result[0], result[1], result[2]
            if isinstance(body, list):
                pass
            elif not isinstance(body, dict):
                t = str(body)
                try:
                    body = json.loads(t) if t else {}
                except (ValueError, json.JSONDecodeError):
                    body = {"_text": t}
            text = "" if text is None else str(text)
            if not text and isinstance(body, dict) and "_text" in body:
                text = str(body.get("_text", ""))
            return int(status) if status is not None else 200, (body or {}), text
    if isinstance(result, dict):
        # Allow a dict that carries an explicit status.
        if "status_code" in result and ("body" in result or "json" in result or "data" in result):
            status = result.get("status_code")
            body = result.get("body", result.get("json", result.get("data", {})))
            if not isinstance(body, dict):
                try:
                    body = json.loads(str(body)) if body else {}
                except (ValueError, json.JSONDecodeError):
                    body = {}
            return int(status) if status is not None else 200, (body or {}), ""
        return 200, result, ""
    if hasattr(result, "status_code"):
        status = getattr(result, "status_code", 200)
        body = None
        json_method = getattr(result, "json", None)
        if callable(json_method):
            try:
                body = json_method()
            except Exception:
                body = None
        if body is None:
            text = getattr(result, "text", None)
            if text is not None:
                try:
                    body = json.loads(text) if str(text).strip() else {}
                except (ValueError, json.JSONDecodeError):
                    body = {}
            else:
                body = {}
        if body is None:
            body = {}
        text = getattr(result, "text", "")
        if text is None:
            text = ""
        return int(status) if status is not None else 200, body, str(text)
    if isinstance(result, str):
        try:
            return 200, json.loads(result), result
        except (ValueError, json.JSONDecodeError):
            return 200, {}, result
    return 200, {}, ""


# ---------------------------------------------------------------------------
# Provider configuration
# ---------------------------------------------------------------------------


def _env(name: str) -> str:
    value = os.environ.get(name)
    if value is None:
        return ""
    return str(value).strip()


def _provider_upper(provider: str) -> str:
    return str(provider).strip().upper()


PROVIDERS = ("google", "github")


def provider_config(provider: str) -> Optional[dict[str, Any]]:
    """Resolve provider config; None when credentials are missing/disabled."""
    p = str(provider).strip().lower()
    if p == "google":
        client_id = _env("GOOGLE_OAUTH_CLIENT_ID")
        client_secret = _env("GOOGLE_OAUTH_CLIENT_SECRET")
        auth_url = "https://accounts.google.com/o/oauth2/v2/auth"
        token_url = "https://oauth2.googleapis.com/token"
        userinfo_url = "https://openidconnect.googleapis.com/v1/userinfo"
        scope = "openid email profile"
    elif p == "github":
        client_id = _env("GITHUB_OAUTH_CLIENT_ID")
        client_secret = _env("GITHUB_OAUTH_CLIENT_SECRET")
        auth_url = "https://github.com/login/oauth/authorize"
        token_url = "https://github.com/login/oauth/access_token"
        userinfo_url = "https://api.github.com/user"
        scope = "read:user user:email"
    else:
        return None

    if not client_id or not client_secret:
        return None

    redirect_uri = _env(f"{_provider_upper(p)}_OAUTH_REDIRECT_URI")
    if not redirect_uri:
        redirect_uri = _env(f"{_provider_upper(p)}_REDIRECT_URI")
    if not redirect_uri:
        redirect_uri = f"http://localhost:8000/auth/oauth/{p}/callback"

    return {
        "provider": p,
        "client_id": client_id,
        "client_secret": client_secret,
        "auth_url": auth_url,
        "token_url": token_url,
        "userinfo_url": userinfo_url,
        "scope": scope,
        "redirect_uri": redirect_uri,
    }


def is_provider_enabled(provider: str) -> bool:
    return provider_config(provider) is not None


# ---------------------------------------------------------------------------
# PKCE
# ---------------------------------------------------------------------------


def generate_pkce() -> tuple[str, str]:
    """Alias-friendly PKCE generator."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _b64url_sha256(value: str) -> str:
    digest = hashlib.sha256(value.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# ---------------------------------------------------------------------------
# Authorization URL
# ---------------------------------------------------------------------------


def build_authorization_url(
    provider: str,
    state: Optional[str] = None,
    code_verifier: Optional[str] = None,
    code_challenge: Optional[str] = None,
    redirect_uri: Optional[str] = None,
    config: Optional[dict[str, Any]] = None,
    client_id: Optional[str] = None,
    scope: Optional[str] = None,
    **kwargs: Any,
) -> str:
    cfg = config if isinstance(config, dict) else provider_config(provider)
    if cfg is None:
        if client_id:
            cfg = {
                "provider": str(provider).strip().lower(),
                "client_id": client_id,
                "auth_url": "",
                "redirect_uri": redirect_uri or f"http://localhost:8000/auth/oauth/{provider}/callback",
                "scope": scope or "openid email profile",
            }
        else:
            raise ValueError("oauth provider not configured")
    if not cfg.get("auth_url"):
        p = str(provider).strip().lower()
        if p == "google":
            cfg = dict(cfg); cfg["auth_url"] = "https://accounts.google.com/o/oauth2/v2/auth"
        elif p == "github":
            cfg = dict(cfg); cfg["auth_url"] = "https://github.com/login/oauth/authorize"
        else:
            pc = provider_config(provider)
            if pc:
                cfg = dict(cfg)
                cfg["auth_url"] = pc.get("auth_url", cfg.get("auth_url", ""))
                cfg.setdefault("client_id", pc.get("client_id"))
                cfg.setdefault("redirect_uri", pc.get("redirect_uri"))

    if state is None:
        state = secrets.token_urlsafe(32)
    if code_verifier is None and code_challenge is None:
        code_verifier = secrets.token_urlsafe(64)
    if code_challenge is None and code_verifier is not None:
        code_challenge = _b64url_sha256(code_verifier)

    cid = client_id or (cfg.get("client_id") if isinstance(cfg, dict) else None)
    ruri = redirect_uri or (cfg.get("redirect_uri") if isinstance(cfg, dict) else None)
    sc = scope or (cfg.get("scope") if isinstance(cfg, dict) else None) or "openid email profile"
    auth_url = cfg.get("auth_url") if isinstance(cfg, dict) else None
    if not auth_url:
        pc = provider_config(provider)
        auth_url = pc["auth_url"] if pc else ""

    params = {
        "client_id": cid,
        "redirect_uri": ruri,
        "response_type": "code",
        "scope": sc,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    # Allow kwargs overrides (e.g. access_type, prompt).
    for k, v in (kwargs or {}).items():
        if v is not None:
            params[k] = v

    return auth_url + "?" + urllib.parse.urlencode(params)


# Aliases
authorization_url = build_authorization_url
create_pkce = generate_pkce
generate_pkce_pair = generate_pkce
pkce = generate_pkce
get_authorization_url = build_authorization_url
build_auth_url = build_authorization_url


# ---------------------------------------------------------------------------
# Code exchange + userinfo
# ---------------------------------------------------------------------------


class OAuthError(Exception):
    """Generic OAuth failure; never carries secrets/codes."""


def exchange_code(
    provider: str,
    code: str,
    redirect_uri: Optional[str] = None,
    code_verifier: Optional[str] = None,
    config: Optional[dict[str, Any]] = None,
    **kwargs: Any,
) -> str:
    cfg = config if isinstance(config, dict) else provider_config(provider)
    if cfg is None:
        raise OAuthError("oauth provider not configured")

    ruri = redirect_uri or cfg.get("redirect_uri")
    data = {
        "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "code": code,
        "redirect_uri": ruri,
        "grant_type": "authorization_code",
    }
    if code_verifier:
        data["code_verifier"] = code_verifier
    for k, v in (kwargs or {}).items():
        if v is not None:
            data[k] = v

    headers = {"Accept": "application/json"}
    result = _invoke_http(http_post, cfg["token_url"], data=data, headers=headers)
    status, body, _text = _parse_response(result)
    if status < 200 or status >= 300:
        raise OAuthError("oauth token exchange failed")
    token = body.get("access_token") if isinstance(body, dict) else None
    if not token:
        raise OAuthError("oauth token exchange failed")
    return str(token)


def fetch_userinfo(
    provider: str,
    access_token: str,
    config: Optional[dict[str, Any]] = None,
    **kwargs: Any,
) -> dict[str, Any]:
    cfg = config if isinstance(config, dict) else provider_config(provider)
    p = str(provider).strip().lower()
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}

    if p == "google":
        url = (cfg.get("userinfo_url") if isinstance(cfg, dict) else None) or "https://openidconnect.googleapis.com/v1/userinfo"
        result = _invoke_http(http_get, url, headers=headers)
        status, body, _text = _parse_response(result)
        if status < 200 or status >= 300 or not isinstance(body, dict):
            raise OAuthError("oauth userinfo failed")
        return {
            "provider": "google",
            "provider_subject": str(body.get("sub")),
            "email": body.get("email"),
            "name": body.get("name"),
            "email_verified": bool(body.get("email_verified")),
        }

    if p == "github":
        user_url = "https://api.github.com/user"
        result = _invoke_http(http_get, user_url, headers=headers)
        status, body, _text = _parse_response(result)
        if status < 200 or status >= 300 or not isinstance(body, dict):
            raise OAuthError("oauth userinfo failed")
        subject = str(body.get("id"))
        name = body.get("name") or body.get("login")
        email = body.get("email")
        verified = False

        # Fetch emails for a verified primary address when needed.
        emails_url = "https://api.github.com/user/emails"
        should_fetch = (not email) or (not verified)
        emails_list = None
        if should_fetch:
            eresult = _invoke_http(http_get, emails_url, headers=headers)
            estatus, ebody, _ = _parse_response(eresult)
            if estatus >= 200 and estatus < 300 and isinstance(ebody, list):
                emails_list = ebody
            elif estatus >= 200 and estatus < 300 and isinstance(ebody, dict):
                # Some fakes wrap list under a key.
                for key in ("data", "emails", "items"):
                    if isinstance(ebody.get(key), list):
                        emails_list = ebody[key]
                        break

        if emails_list:
            chosen = None
            for item in emails_list:
                if not isinstance(item, dict):
                    continue
                if item.get("primary") and item.get("verified"):
                    chosen = item
                    break
            if chosen is None:
                for item in emails_list:
                    if isinstance(item, dict) and item.get("verified"):
                        chosen = item
                        break
            if chosen is not None:
                email = chosen.get("email", email)
                verified = True

        return {
            "provider": "github",
            "provider_subject": subject,
            "email": email,
            "name": name,
            "email_verified": bool(verified),
        }

    raise OAuthError("unknown oauth provider")


# ---------------------------------------------------------------------------
# Link table (provider, provider_subject) -> user
# ---------------------------------------------------------------------------

oauth_accounts: Table = None  # type: ignore[assignment]


def _ensure_oauth_table() -> None:
    global oauth_accounts
    if oauth_accounts is not None and oauth_accounts in Base.metadata.tables.values():
        # already defined
        if "oauth_accounts" in Base.metadata.tables:
            oauth_accounts = Base.metadata.tables["oauth_accounts"]
            return
    if "oauth_accounts" in Base.metadata.tables:
        oauth_accounts = Base.metadata.tables["oauth_accounts"]
        return
    oauth_accounts = Table(
        "oauth_accounts",
        Base.metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("provider", String(32), nullable=False, index=True),
        Column("provider_subject", String(255), nullable=False, index=True),
        Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
        UniqueConstraint("provider", "provider_subject", name="uq_oauth_provider_subject"),
        Index("ix_oauth_accounts_user", "user_id"),
    )


_ensure_oauth_table()


def _make_org(db: Session, name: str) -> Any:
    from app.models import Organization

    safe = (name or "user").split("@")[0] if "@" in (name or "") else (name or "user")
    slug_base = f"org-{safe}".lower().replace(" ", "-")[:64] or "org-user"
    slug = slug_base
    i = 1
    while db.query(Organization).filter(Organization.slug == slug).first():
        slug = f"{slug_base}-{i}"
        i += 1
    org = Organization(name=safe or "user", slug=slug, is_active=True)
    db.add(org)
    db.flush()
    return org


def _unique_email(db: Session, desired: str) -> str:
    from app.models import User

    email = desired
    i = 1
    while db.query(User).filter(User.email == email).first() is not None:
        local, _, domain = desired.partition("@")
        email = f"{local}+{i}@{domain}" if domain else f"{desired}+{i}"
        i += 1
    return email


def find_or_create_user(db: Session, provider: str, profile: dict[str, Any]) -> User:
    """Find or create a local user for an OAuth profile; link via oauth_accounts."""
    p = str(provider).strip().lower()
    subject = str(profile.get("provider_subject") or profile.get("sub") or profile.get("id"))
    email = profile.get("email")
    name = profile.get("name")
    email_verified = bool(profile.get("email_verified"))

    # Reuse existing link.
    row = db.execute(
        select(oauth_accounts).where(
            oauth_accounts.c.provider == p,
            oauth_accounts.c.provider_subject == subject,
        )
    ).mappings().first()
    if row is not None:
        user = db.get(User, int(row["user_id"]))
        if user is not None:
            if email_verified:
                try:
                    user.is_verified = True
                except Exception:
                    pass
            db.commit()
            return user

    # Match verified email.
    user = None
    if email and email_verified:
        user = db.query(User).filter(User.email == email).first()
        if user is not None and not getattr(user, "is_verified", False) and getattr(user, "hashed_password", None):
            # V4-007: never silently verify/link a pre-existing password
            # account.  Require password re-authentication first (surfaced
            # to the caller as a distinct failure, no session issued).
            raise OAuthLinkRequiresReauth("existing unverified password account")

    if user is None:
        org_name = name or (str(email).split("@")[0] if email else p)
        org = _make_org(db, org_name or "user")
        safe_email = email or f"{p}_{subject}@oauth.local"
        safe_email = _unique_email(db, safe_email)
        from app.core.security import hash_password

        user = User(
            email=safe_email,
            hashed_password=hash_password(secrets.token_urlsafe(32)),
            full_name=name,
            organization_id=org.id,
            is_active=True,
            is_admin=False,
        )
        db.add(user)
        db.flush()
        if getattr(org, "owner_id", None) is None:
            org.owner_id = user.id
        from app.models import OrganizationMember, Entitlement, Tier

        db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
        db.add(
            Entitlement(
                organization_id=org.id,
                user_id=user.id,
                tier=Tier.BASIC,
                allowed_modes=["SINGLE"],
                limits={},
            )
        )

    if email_verified:
        try:
            user.is_verified = True
        except Exception:
            pass

    # Link (guard against duplicate).
    existing_link = db.execute(
        select(oauth_accounts).where(
            oauth_accounts.c.provider == p,
            oauth_accounts.c.provider_subject == subject,
        )
    ).mappings().first()
    if existing_link is None:
        db.execute(
            insert(oauth_accounts).values(
                provider=p,
                provider_subject=subject,
                user_id=int(user.id),
                created_at=datetime.now(timezone.utc),
            )
        )
    db.commit()
    db.refresh(user)
    return user