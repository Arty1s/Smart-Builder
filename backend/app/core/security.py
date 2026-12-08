from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from cryptography.fernet import Fernet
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
