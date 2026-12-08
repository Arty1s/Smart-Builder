"""Persistent, single-use refresh-token store (no ORM model edits required).

The table is registered directly on the existing declarative ``Base.metadata``
from ``app.models``. It is additive: no model file is touched and no existing
table is modified. ``Base.metadata.create_all`` (already called by
``app.db.init_db`` and by the test fixtures) creates it automatically because
``app.api.auth`` imports this module when the application is assembled.

Security properties:

* Only a SHA-256 hash of the opaque token is stored at rest. The raw token is
  returned exactly once to the caller and never logged.
* Rotation is single-use: presenting a used token revokes the whole token
  family (reuse detection) — including tokens issued after it.
* Expired tokens are rejected and their family is revoked on presentation.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    delete,
    select,
    update,
)

from app.core.config import settings
from app.core.security import generate_refresh_token, hash_refresh_token
from app.models import Base

INVALID = "invalid"
EXPIRED = "expired"
REVOKED = "revoked"
REUSE_DETECTED = "reuse_detected"


class RefreshTokenError(Exception):
    """Raised when a refresh token is invalid, expired or reused."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# Define-once registration: importlib.reload() and multiple importers must not
# raise "Table 'refresh_tokens' is already defined for this MetaData instance".
if "refresh_tokens" in Base.metadata.tables:
    refresh_tokens: Table = Base.metadata.tables["refresh_tokens"]
else:
    refresh_tokens = Table(
        "refresh_tokens",
        Base.metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column(
            "user_id",
            Integer,
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        Column("family_id", String(64), nullable=False, index=True),
        Column("token_hash", String(64), nullable=False, unique=True, index=True),
        Column("issued_at", DateTime(timezone=True), nullable=False, default=_utcnow),
        Column("expires_at", DateTime(timezone=True), nullable=False),
        Column("used_at", DateTime(timezone=True), nullable=True),
        Column("revoked_at", DateTime(timezone=True), nullable=True),
        Column("reuse_detected_at", DateTime(timezone=True), nullable=True),
        Column("replaced_by_hash", String(64), nullable=True),
        Index("ix_refresh_tokens_family_hash", "family_id", "token_hash"),
    )


@dataclass(frozen=True)
class RotatedRefresh:
    """Result of a successful rotation. ``token`` is shown to the caller once."""

    user_id: int
    family_id: str
    token: str


def _as_utc(value: datetime | Any) -> datetime:
    """SQLite drops tzinfo; normalize stored datetimes to aware UTC."""
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _ttl() -> timedelta:
    return timedelta(days=max(1, int(settings.REFRESH_TOKEN_TTL_DAYS)))


def issue_refresh(db, user_id: int) -> tuple[str, str]:
    """Create a new token family; return ``(raw_token, family_id)``."""
    raw = generate_refresh_token()
    family_id = generate_refresh_token(24)
    now = _utcnow()
    db.execute(
        refresh_tokens.insert().values(
            user_id=int(user_id),
            family_id=family_id,
            token_hash=hash_refresh_token(raw),
            issued_at=now,
            expires_at=now + _ttl(),
        )
    )
    db.commit()
    return raw, family_id


def _find_by_hash(db, token_hash: str):
    return db.execute(
        select(refresh_tokens).where(refresh_tokens.c.token_hash == token_hash)
    ).mappings().first()


def _revoke_family(db, family_id: str, when: datetime) -> None:
    db.execute(
        update(refresh_tokens)
        .where(
            refresh_tokens.c.family_id == family_id,
            refresh_tokens.c.revoked_at.is_(None),
        )
        .values(revoked_at=when)
    )


def rotate_refresh(db, raw_token: str) -> RotatedRefresh:
    """Consume ``raw_token`` and return a fresh token in the same family.

    Re-use of an already consumed (or revoked) token revokes every token in
    its family before raising ``RefreshTokenError(REUSE_DETECTED|REVOKED)``.
    """
    if not raw_token or not isinstance(raw_token, str):
        raise RefreshTokenError(INVALID)
    token_hash = hash_refresh_token(raw_token)
    row = _find_by_hash(db, token_hash)
    if row is None:
        raise RefreshTokenError(INVALID)

    now = _utcnow()
    expires_at = _as_utc(row["expires_at"])
    if expires_at <= now:
        _revoke_family(db, row["family_id"], now)
        db.execute(
            update(refresh_tokens)
            .where(refresh_tokens.c.token_hash == token_hash)
            .values(revoked_at=now)
        )
        db.commit()
        raise RefreshTokenError(EXPIRED)

    if row["used_at"] is not None or row["reuse_detected_at"] is not None:
        _revoke_family(db, row["family_id"], now)
        db.execute(
            update(refresh_tokens)
            .where(refresh_tokens.c.token_hash == token_hash)
            .values(reuse_detected_at=now, revoked_at=row["revoked_at"] or now)
        )
        db.commit()
        raise RefreshTokenError(REUSE_DETECTED)

    if row["revoked_at"] is not None:
        db.execute(
            update(refresh_tokens)
            .where(refresh_tokens.c.token_hash == token_hash)
            .values(reuse_detected_at=now)
        )
        db.commit()
        raise RefreshTokenError(REVOKED)

    new_raw = generate_refresh_token()
    new_hash = hash_refresh_token(new_raw)
    db.execute(
        update(refresh_tokens)
        .where(refresh_tokens.c.token_hash == token_hash)
        .values(used_at=now, replaced_by_hash=new_hash)
    )
    db.execute(
        refresh_tokens.insert().values(
            user_id=row["user_id"],
            family_id=row["family_id"],
            token_hash=new_hash,
            issued_at=now,
            expires_at=now + _ttl(),
        )
    )
    db.commit()
    return RotatedRefresh(user_id=int(row["user_id"]), family_id=row["family_id"], token=new_raw)


def revoke_family_for_token(db, raw_token: str) -> int:
    """Revoke the whole family owning ``raw_token`` (logout)."""
    if not raw_token:
        return 0
    row = _find_by_hash(db, hash_refresh_token(raw_token))
    if row is None:
        return 0
    result = db.execute(
        update(refresh_tokens)
        .where(
            refresh_tokens.c.family_id == row["family_id"],
            refresh_tokens.c.revoked_at.is_(None),
        )
        .values(revoked_at=_utcnow())
    )
    db.commit()
    return result.rowcount or 0


def revoke_user_sessions_for_token(db, raw_token: str) -> int:
    """Revoke every active refresh session belonging to the token's owner."""
    if not raw_token:
        return 0
    row = _find_by_hash(db, hash_refresh_token(raw_token))
    if row is None:
        return 0
    return revoke_all_for_user(db, row["user_id"])


def revoke_all_for_user(db, user_id: int) -> int:
    """Revoke every active refresh session of a user (password change/admin action)."""
    result = db.execute(
        update(refresh_tokens)
        .where(
            refresh_tokens.c.user_id == int(user_id),
            refresh_tokens.c.revoked_at.is_(None),
        )
        .values(revoked_at=_utcnow())
    )
    db.commit()
    return result.rowcount or 0


def prune_expired(db) -> int:
    """Remove expired rows (housekeeping helper; safe to call periodically)."""
    result = db.execute(delete(refresh_tokens).where(refresh_tokens.c.expires_at < _utcnow()))
    db.commit()
    return result.rowcount or 0
