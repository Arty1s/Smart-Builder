from __future__ import annotations

import hashlib
import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from cryptography.fernet import Fernet
from fastapi import Response
from jose import JWTError, jwt

from app.core.config import settings

SENSITIVE_KEYS = {
    "password",
    "hashed_password",
    "secret",
    "api_key",
    "apikey",
    "api-key",
    "token",
    "access_token",
    "refresh_token",
    "credentials",
    "credential",
    "encrypted_blob",
    "authorization",
    "private_key",
}


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def create_access_token(subject: Any, expires_delta: timedelta | None = None, extra: dict | None = None) -> str:
    if expires_delta is None:
        expires_delta = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    now = datetime.now(timezone.utc)
    payload = {"sub": str(subject), "iat": int(now.timestamp()), "exp": int((now + expires_delta).timestamp())}
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])


def _fernet() -> Fernet:
    key = settings.CREDENTIALS_KEY
    if isinstance(key, str):
        key = key.encode("utf-8")
    return Fernet(key)


def encrypt_secret(value: str) -> bytes:
    return _fernet().encrypt(value.encode("utf-8"))


def decrypt_secret(blob: bytes | str) -> str:
    if isinstance(blob, str):
        blob = blob.encode("utf-8")
    return _fernet().decrypt(blob).decode("utf-8")


def encrypt_credentials(data: Any) -> bytes:
    if isinstance(data, (bytes, bytearray)):
        return _fernet().encrypt(bytes(data))
    if isinstance(data, str):
        return _fernet().encrypt(data.encode("utf-8"))
    return _fernet().encrypt(json.dumps(data).encode("utf-8"))


def decrypt_credentials(blob: bytes | str) -> Any:
    if isinstance(blob, str):
        blob = blob.encode("utf-8")
    raw = _fernet().decrypt(blob)
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return raw.decode("utf-8")


def redact_dict(obj: Any, sensitive: set[str] | None = None) -> Any:
    sensitive = sensitive or SENSITIVE_KEYS

    def is_sensitive(key: Any) -> bool:
        if not isinstance(key, str):
            return False
        low = key.lower().replace("-", "_")
        return low in sensitive or any(s in low for s in ("secret", "password", "token", "api_key", "credential"))

    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if is_sensitive(k):
                out[k] = "***"
            else:
                out[k] = redact_dict(v, sensitive)
        return out
    if isinstance(obj, list):
        return [redact_dict(item, sensitive) for item in obj]
    if isinstance(obj, tuple):
        return [redact_dict(item, sensitive) for item in obj]
    return obj


# Convenience aliases
encrypt = encrypt_credentials
decrypt = decrypt_credentials
encrypt_value = encrypt_secret
decrypt_value = decrypt_secret


def redact(value: Any) -> str:
    if value is None:
        return "<unset>"
    return "***"


# ---------------------------------------------------------------------------
# Opaque refresh tokens and cookie transport
# ---------------------------------------------------------------------------
def generate_refresh_token(nbytes: int = 48) -> str:
    """Return a high-entropy opaque token (URL-safe, never a JWT)."""
    return secrets.token_urlsafe(nbytes)


def new_csrf_token() -> str:
    """Return a double-submit CSRF cookie value."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    """SHA-256 of the raw refresh token — the only form stored at rest."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _cookie_kwargs(max_age: int) -> dict:
    return {
        "path": "/",
        "max_age": max_age,
        "secure": settings.cookie_secure,
        "httponly": True,
        "samesite": settings.COOKIE_SAMESITE,
    }


def set_access_cookie(response: Response, token: str) -> None:
    """Attach the access JWT as an HttpOnly cookie (Bearer body also retained)."""
    response.set_cookie(
        key=settings.ACCESS_TOKEN_COOKIE,
        value=token,
        **_cookie_kwargs(max(1, int(settings.ACCESS_TOKEN_EXPIRE_MINUTES) * 60)),
    )


def set_refresh_cookie(response: Response, token: str) -> None:
    """Attach the opaque refresh token as an HttpOnly cookie."""
    response.set_cookie(
        key=settings.REFRESH_TOKEN_COOKIE,
        value=token,
        **_cookie_kwargs(max(1, int(settings.REFRESH_TOKEN_TTL_DAYS) * 86400)),
    )


def set_csrf_cookie(response: Response, token: str) -> None:
    """Attach the readable double-submit CSRF cookie (never a secret token)."""
    response.set_cookie(
        key=settings.CSRF_COOKIE,
        value=token,
        path="/",
        max_age=max(1, int(settings.REFRESH_TOKEN_TTL_DAYS) * 86400),
        secure=settings.cookie_secure,
        httponly=False,
        samesite=settings.COOKIE_SAMESITE,
    )


def clear_auth_cookies(response: Response) -> None:
    """Expire all authentication cookies on logout."""
    for name in (settings.ACCESS_TOKEN_COOKIE, settings.REFRESH_TOKEN_COOKIE, settings.CSRF_COOKIE):
        response.delete_cookie(key=name, path="/")
