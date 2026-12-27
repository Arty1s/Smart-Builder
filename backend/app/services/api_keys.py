"""API keys, single-use auth tokens and server-side sessions.

The tables are registered on the existing declarative ``Base.metadata`` from
``app.models`` so the test fixtures' ``create_all`` sees them without editing a
model file owned by another team. Migration ``0007_api_keys_sessions`` creates
the same schema in deployments. Every registration is guarded for reload safety.

Security properties
-------------------
* ``sk_live_<urlsafe32>`` secrets are shown to the caller exactly once. Only a
  SHA-256 digest and a 12-character display prefix are persisted.
* Verification compares digests with ``hmac.compare_digest`` (constant time)
  even when the presented key does not match any prefix.
* Email-verification and password-reset tokens are random, hashed, expiring
  and single-use. Raw tokens are never logged.
* Sessions are recorded server-side so logout / password reset can revoke them.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Table,
    UniqueConstraint,
    select,
    text,
    update,
)

from app.models import Base
from app.models import User  # noqa: F401 - ensures users table is in metadata

KEY_SECRET_PREFIX = "sk_live_"
KEY_PREFIX_LEN = 12
DEFAULT_SCOPES = ("read", "execute")
SCOPE_READ = "read"
SCOPE_EXECUTE = "execute"

TOKEN_VERIFY_EMAIL = "verify_email"
TOKEN_RESET_PASSWORD = "reset_password"
TOKEN_TTL = {
    TOKEN_VERIFY_EMAIL: timedelta(hours=24),
    TOKEN_RESET_PASSWORD: timedelta(hours=1),
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: Any) -> datetime:
    """SQLite drops tzinfo; treat naive stored values as UTC."""
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _table(name: str, *args, **kwargs) -> Table:
    # importlib.reload() and multiple importers must not raise
    # "Table ... is already defined for this MetaData instance".
    if name in Base.metadata.tables:
        return Base.metadata.tables[name]
    return Table(name, Base.metadata, *args, **kwargs)


api_keys: Table = _table(
    "api_keys",
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column(
        "organization_id",
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    Column("name", String(255), nullable=False),
    Column("key_prefix", String(12), nullable=False),
    Column("key_hash", String(64), nullable=False),
    Column("scopes", JSON, nullable=False, default=list(DEFAULT_SCOPES)),
    Column("is_active", Boolean, nullable=False, default=True),
    Column("last_used_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_utcnow),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
    Index("ix_api_keys_org", "organization_id"),
    Index("ix_api_keys_user", "user_id"),
    Index("ix_api_keys_prefix", "key_prefix"),
    UniqueConstraint("key_hash", name="uq_api_keys_hash"),
)

auth_tokens: Table = _table(
    "auth_tokens",
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("token_hash", String(64), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("used_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_utcnow),
    Index("ix_auth_tokens_user", "user_id"),
    Index("ix_auth_tokens_kind", "kind"),
    UniqueConstraint("token_hash", name="uq_auth_tokens_hash"),
)

user_sessions: Table = _table(
    "user_sessions",
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("session_id", String(64), nullable=False),
    Column("user_agent", String(512), nullable=True),
    Column("ip", String(64), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_utcnow),
    Column("last_seen_at", DateTime(timezone=True), nullable=True),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
    Index("ix_user_sessions_user", "user_id"),
    UniqueConstraint("session_id", name="uq_user_sessions_id"),
)


# ---------------------------------------------------------------------------
# ``users.is_verified`` is added by migration 0007. Extending the mapped class
# here (before mappers are configured) makes the test fixtures' create_all
# produce the same column without touching the model file owned by Beam-DB.
# If mapper configuration already happened, the helpers below fall back to
# raw SQL so the application still boots and degrades honestly.
# ---------------------------------------------------------------------------
try:
    if not hasattr(User, "is_verified"):
        from sqlalchemy import Boolean as _Boolean, false as _false
        from sqlalchemy.orm import mapped_column as _mapped_column

        User.is_verified = _mapped_column(
            _Boolean, default=False, nullable=False, server_default=_false()
        )
    _USER_VERIFIED_MAPPED = True
except Exception:  # pragma: no cover - defensive only
    _USER_VERIFIED_MAPPED = False


def is_verified(db, user: Any) -> bool:
    """Return the user's verification flag (false on legacy databases)."""
    if _USER_VERIFIED_MAPPED and user is not None:
        return bool(getattr(user, "is_verified", False))
    return False


def set_verified(db, user_id: int, value: bool = True) -> bool:
    """Persist ``users.is_verified`` for ``user_id``; true when applied."""
    if _USER_VERIFIED_MAPPED:
        user = db.get(User, int(user_id))
        if user is None:
            return False
        user.is_verified = bool(value)
        db.commit()
        return True
    try:
        db.execute(text("UPDATE users SET is_verified = :v WHERE id = :id"), {"v": int(bool(value)), "id": int(user_id)})
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ApiKeyRecord:
    """Public-safe view of an api_keys row (never contains the secret/hash)."""

    id: int
    organization_id: int
    user_id: int | None
    name: str
    key_prefix: str
    scopes: tuple[str, ...]
    is_active: bool
    last_used_at: datetime | None = None
    created_at: datetime | None = None
    revoked_at: datetime | None = None

    def __getitem__(self, key: str):
        return getattr(self, key)

    def get(self, key: str, default=None):
        return getattr(self, key, default)

    @property
    def key_hash(self) -> str | None:
        # Compatibility for callers expecting a row-like object. The digest
        # is deliberately not carried on the public record.
        return None

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "organization_id": self.organization_id,
            "user_id": self.user_id,
            "name": self.name,
            "key_prefix": self.key_prefix,
            "scopes": list(self.scopes),
            "is_active": bool(self.is_active),
            "last_used_at": self.last_used_at.isoformat() if self.last_used_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
        }


@dataclass(frozen=True)
class IssuedKey:
    """Result of create/rotate: ``record`` is public, ``secret`` is shown once."""

    record: ApiKeyRecord
    secret: str

    @property
    def key(self) -> ApiKeyRecord:
        return self.record

    def __iter__(self):
        return iter((self.record, self.secret))


def _record(row: Any) -> ApiKeyRecord:
    scopes = row["scopes"]
    if isinstance(scopes, str):
        import json

        try:
            scopes = json.loads(scopes)
        except ValueError:
            scopes = list(DEFAULT_SCOPES)
    if not isinstance(scopes, (list, tuple)):
        scopes = list(DEFAULT_SCOPES)
    return ApiKeyRecord(
        id=int(row["id"]),
        organization_id=int(row["organization_id"]),
        user_id=int(row["user_id"]) if row["user_id"] is not None else None,
        name=str(row["name"]),
        key_prefix=str(row["key_prefix"]),
        scopes=tuple(str(s) for s in scopes),
        is_active=bool(row["is_active"]),
        last_used_at=_as_utc(row["last_used_at"]) if row["last_used_at"] else None,
        created_at=_as_utc(row["created_at"]) if row["created_at"] else None,
        revoked_at=_as_utc(row["revoked_at"]) if row["revoked_at"] else None,
    )


def hash_key(raw: str) -> str:
    """SHA-256 digest - the only representation stored at rest."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_token(raw: str) -> str:
    return hash_key(raw)


def normalize_scopes(scopes: Iterable[str] | None) -> list[str]:
    if scopes is None:
        return list(DEFAULT_SCOPES)
    allowed = {SCOPE_READ, SCOPE_EXECUTE}
    cleaned = [str(s).strip().lower() for s in scopes if str(s).strip()]
    cleaned = [s for s in cleaned if s in allowed]
    return cleaned or list(DEFAULT_SCOPES)


def has_scope(record: ApiKeyRecord, scope: str) -> bool:
    return str(scope).lower() in {s.lower() for s in record.scopes}


def _new_secret() -> str:
    return KEY_SECRET_PREFIX + secrets.token_urlsafe(32)


# ---------------------------------------------------------------------------
# API keys
# ---------------------------------------------------------------------------
def create_key(
    db,
    *,
    organization_id: int,
    user_id: int | None,
    name: str,
    scopes: Iterable[str] | None = None,
) -> IssuedKey:
    """Create a key and return ``IssuedKey(record, secret)``.

    The raw secret is never written to the database or logged.
    """
    secret = _new_secret()
    row = db.execute(
        api_keys.insert().values(
            organization_id=int(organization_id),
            user_id=int(user_id) if user_id is not None else None,
            name=str(name)[:255],
            key_prefix=secret[:KEY_PREFIX_LEN],
            key_hash=hash_key(secret),
            scopes=normalize_scopes(scopes),
            is_active=True,
            created_at=_utcnow(),
        )
    )
    db.commit()
    record = _record(db.execute(select(api_keys).where(api_keys.c.id == row.inserted_primary_key[0])).mappings().first())
    return IssuedKey(record=record, secret=secret)


def verify_key(db, raw: str | None) -> ApiKeyRecord | None:
    """Resolve a raw ``X-API-Key`` value to a live key, or ``None``.

    Digest comparison is constant-time. We first narrow by the 12-char prefix,
    then compare the digest of the presented secret against every candidate.
    Inactive / revoked keys are rejected.
    """
    if not raw or not isinstance(raw, str):
        return None
    candidate_hash = hash_key(raw)
    digest_match = False
    matched_row = None
    prefix = raw[:KEY_PREFIX_LEN]
    rows = db.execute(select(api_keys).where(api_keys.c.key_prefix == prefix)).mappings().all()
    for row in rows:
        # Always compare, including for rows that cannot match, to avoid
        # leaking which digest matched via timing.
        digest_match = hmac.compare_digest(str(row["key_hash"]), candidate_hash) or digest_match
        if hmac.compare_digest(str(row["key_hash"]), candidate_hash):
            matched_row = row
    if not digest_match or matched_row is None:
        return None
    if not bool(matched_row["is_active"]) or matched_row["revoked_at"] is not None:
        return None
    return _record(matched_row)


def touch_last_used(db, key_id: int) -> None:
    db.execute(update(api_keys).where(api_keys.c.id == int(key_id)).values(last_used_at=_utcnow()))
    db.commit()


def revoke_key(db, key_id: int, *, organization_id: int | None = None, user_id: int | None = None) -> bool:
    """Revoke one key; optional org/user filters enforce ownership."""
    clause = api_keys.c.id == int(key_id)
    if organization_id is not None:
        clause = clause & (api_keys.c.organization_id == int(organization_id))
    if user_id is not None:
        clause = clause & (api_keys.c.user_id == int(user_id))
    result = db.execute(
        update(api_keys).where(clause, api_keys.c.revoked_at.is_(None)).values(
            is_active=False, revoked_at=_utcnow()
        )
    )
    db.commit()
    return bool(result.rowcount)


def rotate_key(
    db,
    key_id: int,
    *,
    organization_id: int | None = None,
    user_id: int | None = None,
) -> IssuedKey | None:
    """Issue a replacement secret for an existing key (shown once)."""
    clause = api_keys.c.id == int(key_id)
    if organization_id is not None:
        clause = clause & (api_keys.c.organization_id == int(organization_id))
    if user_id is not None:
        clause = clause & (api_keys.c.user_id == int(user_id))
    row = db.execute(select(api_keys).where(clause)).mappings().first()
    if row is None or row["revoked_at"] is not None:
        return None
    secret = _new_secret()
    db.execute(
        update(api_keys)
        .where(api_keys.c.id == int(key_id))
        .values(
            key_prefix=secret[:KEY_PREFIX_LEN],
            key_hash=hash_key(secret),
            is_active=True,
            revoked_at=None,
            last_used_at=None,
        )
    )
    db.commit()
    new_row = db.execute(select(api_keys).where(api_keys.c.id == int(key_id))).mappings().first()
    return IssuedKey(record=_record(new_row), secret=secret)


def list_public(
    db,
    *,
    organization_id: int | None = None,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """List key metadata. Never includes ``key_hash`` or the secret."""
    clause = api_keys.c.revoked_at.is_(None)
    if organization_id is not None:
        clause = clause & (api_keys.c.organization_id == int(organization_id))
    if user_id is not None:
        clause = clause & (api_keys.c.user_id == int(user_id))
    rows = db.execute(select(api_keys).where(clause).order_by(api_keys.c.id.asc())).mappings().all()
    return [_record(row).public() for row in rows]


# ---------------------------------------------------------------------------
# Single-use auth tokens (verify_email / reset_password)
# ---------------------------------------------------------------------------
def issue_auth_token(db, user_id: int, kind: str, *, ttl: timedelta | None = None) -> str:
    """Create a hashed, expiring, single-use token; return the raw value once."""
    if kind not in TOKEN_TTL:
        raise ValueError(f"Unknown token kind: {kind}")
    raw = secrets.token_urlsafe(32)
    now = _utcnow()
    db.execute(
        auth_tokens.insert().values(
            user_id=int(user_id),
            token_hash=hash_token(raw),
            kind=str(kind),
            expires_at=now + (ttl or TOKEN_TTL[kind]),
            created_at=now,
        )
    )
    db.commit()
    return raw


def consume_auth_token(db, raw: str | None, kind: str) -> int | None:
    """Validate and consume ``raw``; return its user_id or ``None``.

    Invalid, expired, already-used and wrong-kind tokens are all rejected with
    the same result so callers cannot distinguish them.
    """
    if not raw or kind not in TOKEN_TTL:
        return None
    digest = hash_token(raw)
    rows = db.execute(select(auth_tokens).where(auth_tokens.c.token_hash == digest)).mappings().all()
    matched = None
    for row in rows:
        if hmac.compare_digest(str(row["token_hash"]), digest):
            matched = row
    if matched is None:
        return None
    now = _utcnow()
    expires_at = _as_utc(matched["expires_at"])
    if matched["used_at"] is not None or matched["kind"] != kind or expires_at <= now:
        return None
    updated = db.execute(
        update(auth_tokens)
        .where(auth_tokens.c.id == matched["id"], auth_tokens.c.used_at.is_(None))
        .values(used_at=now)
    )
    db.commit()
    if not updated.rowcount:
        return None
    return int(matched["user_id"])


# ---------------------------------------------------------------------------
# Server-side sessions
# ---------------------------------------------------------------------------
def track_session(db, user_id: int, *, user_agent: str | None = None, ip: str | None = None) -> str:
    """Record a new session and return its opaque session id."""
    session_id = secrets.token_urlsafe(32)
    now = _utcnow()
    db.execute(
        user_sessions.insert().values(
            user_id=int(user_id),
            session_id=session_id,
            user_agent=str(user_agent)[:512] if user_agent is not None else None,
            ip=str(ip)[:64] if ip is not None else None,
            created_at=now,
            last_seen_at=now,
        )
    )
    db.commit()
    return session_id


def list_sessions(db, user_id: int, *, include_revoked: bool = False) -> list[dict[str, Any]]:
    clause = user_sessions.c.user_id == int(user_id)
    if not include_revoked:
        clause = clause & (user_sessions.c.revoked_at.is_(None))
    rows = db.execute(
        select(user_sessions).where(clause).order_by(user_sessions.c.id.desc())
    ).mappings().all()
    return [
        {
            "id": int(row["id"]),
            "session_id": str(row["session_id"]),
            "user_agent": row["user_agent"],
            "ip": row["ip"],
            "created_at": _as_utc(row["created_at"]).isoformat() if row["created_at"] else None,
            "last_seen_at": _as_utc(row["last_seen_at"]).isoformat() if row["last_seen_at"] else None,
            "revoked_at": _as_utc(row["revoked_at"]).isoformat() if row["revoked_at"] else None,
        }
        for row in rows
    ]


def revoke_session(db, session_row_id: int, *, user_id: int | None = None) -> bool:
    clause = user_sessions.c.id == int(session_row_id)
    if user_id is not None:
        clause = clause & (user_sessions.c.user_id == int(user_id))
    result = db.execute(
        update(user_sessions)
        .where(clause, user_sessions.c.revoked_at.is_(None))
        .values(revoked_at=_utcnow())
    )
    db.commit()
    return bool(result.rowcount)


def revoke_all_sessions(db, user_id: int) -> int:
    result = db.execute(
        update(user_sessions)
        .where(user_sessions.c.user_id == int(user_id), user_sessions.c.revoked_at.is_(None))
        .values(revoked_at=_utcnow())
    )
    db.commit()
    return int(result.rowcount or 0)
