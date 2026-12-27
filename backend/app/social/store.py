"""Media files, access tokens and post status shared by the API and the browser service."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import InvalidToken
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import _fernet
from app.models import SocialPost, SocialSettings

MAX_MEDIA_BYTES = 95 * 1024 * 1024  # just under Cloudflare's 100 MB request cap
TICKET_TTL_SECONDS = 60
MEDIA_ID = re.compile(r"^[0-9a-f]{32}\.(jpg|png|gif|webp|mp4|mov)$")
MIME = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
    "mp4": "video/mp4",
    "mov": "video/quicktime",
}


def now() -> datetime:
    return datetime.now(timezone.utc)


def utc(dt: datetime | None) -> datetime | None:
    if dt is None or dt.tzinfo:
        return dt
    return dt.replace(tzinfo=timezone.utc)


# -- media ------------------------------------------------------------------
def media_dir() -> Path:
    return Path(os.getenv("STORAGE_PATH", "./storage")).resolve() / "social"


def media_path(media_id: str) -> Path:
    if not MEDIA_ID.match(media_id or ""):
        raise ValueError("bad media id")
    return media_dir() / media_id


def sniff_ext(head: bytes) -> str | None:
    """File type from its first bytes. The client's name and type are not trusted."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand == b"qt  ":
            return "mov"
        if brand[:3] in (b"hei", b"hev", b"avi", b"mif"):  # HEIC/AVIF stills
            return None
        return "mp4"
    return None


# -- tokens -----------------------------------------------------------------
def service_token() -> str:
    """Shared secret between the API and the browser service, from JWT_SECRET."""
    return hmac.new(settings.JWT_SECRET.encode(), b"social-browser-service", hashlib.sha256).hexdigest()


def make_ticket(user_id: int) -> str:
    """Short-lived pass for the live-view WebSocket.

    Browsers send cookies on cross-site WebSocket handshakes, so the socket
    takes a ticket from a CSRF-protected request instead of the cookie.
    """
    return _fernet().encrypt(json.dumps({"social_live": int(user_id)}).encode()).decode()


def read_ticket(ticket: str) -> int | None:
    try:
        return int(json.loads(_fernet().decrypt(ticket.encode(), ttl=TICKET_TTL_SECONDS))["social_live"])
    except (InvalidToken, ValueError, KeyError, TypeError):
        return None


# -- state ------------------------------------------------------------------
def get_settings(db: Session) -> SocialSettings:
    row = db.get(SocialSettings, 1)
    if row is None:
        row = SocialSettings(id=1, paused=False)
        db.add(row)
        db.flush()
    return row


def refresh_post(post: SocialPost) -> None:
    """A scheduled post is done once nothing is left to do for any account."""
    if post.status not in ("scheduled", "done"):
        return
    open_states = {"pending", "running", "waiting"}
    post.status = "scheduled" if any(d.status in open_states for d in post.deliveries) else "done"


def delivery_text(post: SocialPost, body_override: str | None) -> str:
    return post.body if body_override is None else body_override
