"""Social hub admin API: accounts, posts, media and the live browser view.

Everything here is for platform admins only (``require_platform_admin``). The
accounts belong to the company, not to a tenant.
"""
from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

import httpx
import websockets
from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, Field, field_validator
from sqlalchemy.orm import Session, defer, selectinload

from app.api.platform_analytics import require_platform_admin
from app.core.deps import csrf_protect, get_db
from app.db import SessionLocal
from app.models import SocialAccount, SocialDelivery, SocialPost, User
from app.services.audit import log_event
from app.social.platforms import PLATFORMS, check_content, clean_page_url, public_catalog
from app.social.store import (
    MAX_MEDIA_BYTES,
    MIME,
    delivery_text,
    get_settings,
    make_ticket,
    media_dir,
    media_path,
    now,
    read_ticket,
    refresh_post,
    service_token,
    sniff_ext,
    utc,
)

logger = logging.getLogger("app.api.social")

router = APIRouter(prefix="/admin/social", tags=["admin-social"])
write = [Depends(csrf_protect)]

EDITABLE = ("draft", "scheduled")


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
class AccountIn(BaseModel):
    platform: str
    name: str = Field(min_length=1, max_length=255)
    page_url: str | None = Field(default=None, max_length=1024)
    publish_mode: Literal["auto", "review"] = "auto"

    @field_validator("platform")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in PLATFORMS:
            raise ValueError("Unknown platform")
        return v


class AccountPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    page_url: str | None = Field(default=None, max_length=1024)
    publish_mode: Literal["auto", "review"] | None = None


class TargetIn(BaseModel):
    account_id: int
    body: str | None = Field(default=None, max_length=70_000)


class PostIn(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    body: str = Field(default="", max_length=70_000)
    link: str | None = Field(default=None, max_length=2048)
    media: list[str] = Field(default_factory=list, max_length=10)
    targets: list[TargetIn] = Field(default_factory=list, max_length=50)
    action: Literal["draft", "schedule", "publish"] = "draft"
    scheduled_at: AwareDatetime | None = None

    @field_validator("link")
    @classmethod
    def _link(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if v and not v.startswith(("https://", "http://")):
            raise ValueError("The link must start with https://")
        return v or None


class SettingsIn(BaseModel):
    paused: bool


class SessionIn(BaseModel):
    account_id: int | None = None
    delivery_id: int | None = None
    purpose: Literal["login", "test", "finish"]


class ResolveIn(BaseModel):
    outcome: Literal["published", "not_published"]


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def _iso(dt: datetime | None) -> str | None:
    dt = utc(dt)
    return dt.isoformat() if dt else None


def _account(a: SocialAccount) -> dict[str, Any]:
    return {
        "id": a.id,
        "platform": a.platform,
        "name": a.name,
        "page_url": a.page_url,
        "status": a.status,
        "publish_mode": a.publish_mode,
        "session_saved_at": _iso(a.session_saved_at),
        "last_published_at": _iso(a.last_published_at),
    }


def _post(p: SocialPost) -> dict[str, Any]:
    return {
        "id": p.id,
        "title": p.title,
        "body": p.body,
        "link": p.link,
        "media": p.media or [],
        "status": p.status,
        "scheduled_at": _iso(p.scheduled_at),
        "created_at": _iso(p.created_at),
        "deliveries": [
            {
                "id": d.id,
                "account_id": d.account_id,
                "body_override": d.body_override,
                "status": d.status,
                "detail": d.detail,
                "external_url": d.external_url,
                "attempts": d.attempts,
                "finished_at": _iso(d.finished_at),
                "submitted": d.submitted_at is not None,
            }
            for d in p.deliveries
        ],
    }


def _get(db: Session, model: Any, row_id: int, label: str) -> Any:
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    return row


def _audit(db: Session, user: User, action: str, kind: str, row_id: Any, **meta: Any) -> None:
    log_event(db, actor_user_id=user.id, org_id=user.organization_id, action=f"social.{action}",
              resource_type=kind, resource_id=row_id, metadata=meta or None)


# ---------------------------------------------------------------------------
# Browser service
# ---------------------------------------------------------------------------
def browser_url() -> str:
    return os.getenv("SOCIAL_BROWSER_URL", "http://127.0.0.1:8100").rstrip("/")


async def _browser(method: str, path: str, json: dict | None = None, timeout: float = 45) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=timeout) as client:
            r = await client.request(method, browser_url() + path, json=json, headers={"X-Social-Token": service_token()})
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="The publishing browser is not running")
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = None
        ok = r.status_code in (404, 409) and isinstance(detail, str)
        raise HTTPException(status_code=r.status_code if ok else 502, detail=detail if ok else "The publishing browser had a problem")
    return r.json()


# ---------------------------------------------------------------------------
# Overview and settings
# ---------------------------------------------------------------------------
@router.get("")
async def hub(user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    """Everything the dashboard shows apart from posts."""
    try:
        session = (await _browser("GET", "/session", timeout=4))["session"]
        online = True
    except HTTPException:
        session, online = None, False
    accounts = (
        db.query(SocialAccount).options(defer(SocialAccount.encrypted_session)).order_by(SocialAccount.id).all()
    )
    paused = get_settings(db).paused
    db.commit()
    return {
        "platforms": public_catalog(),
        "accounts": [_account(a) for a in accounts],
        "paused": paused,
        "browser": {"online": online, "session": session},
    }


@router.put("/settings", dependencies=write)
def update_settings(body: SettingsIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    get_settings(db).paused = body.paused
    db.commit()
    _audit(db, user, "pause" if body.paused else "resume", "social_settings", 1)
    return {"paused": body.paused}


# ---------------------------------------------------------------------------
# Accounts
# ---------------------------------------------------------------------------
def _page_url(platform: str, url: str | None) -> str | None:
    try:
        return clean_page_url(PLATFORMS[platform], url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/accounts", status_code=201, dependencies=write)
def create_account(body: AccountIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    a = SocialAccount(
        platform=body.platform,
        name=body.name.strip(),
        page_url=_page_url(body.platform, body.page_url),
        publish_mode=body.publish_mode,
        status="logged_out",
        created_by=user.id,
    )
    db.add(a)
    db.commit()
    _audit(db, user, "account.create", "social_account", a.id, platform=a.platform)
    return _account(a)


@router.patch("/accounts/{account_id}", dependencies=write)
def update_account(
    account_id: int, body: AccountPatch, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    a = _get(db, SocialAccount, account_id, "Account")
    if body.name is not None:
        a.name = body.name.strip()
    if "page_url" in body.model_fields_set:
        a.page_url = _page_url(a.platform, body.page_url)
    if body.publish_mode is not None:
        a.publish_mode = body.publish_mode
    db.commit()
    return _account(a)


async def _not_in_use(account_id: int) -> None:
    """The browser saves a login when it closes, which would undo a log out."""
    try:
        session = (await _browser("GET", "/session", timeout=4))["session"]
    except HTTPException:
        return
    if session and session["account_id"] == account_id:
        raise HTTPException(status_code=409, detail="This account is open in the browser. Close that first.")


@router.post("/accounts/{account_id}/logout", dependencies=write)
async def logout_account(
    account_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    """Forget the saved login. The platform still lists the session until it expires."""
    a = _get(db, SocialAccount, account_id, "Account")
    await _not_in_use(account_id)
    a.encrypted_session, a.session_saved_at, a.status = None, None, "logged_out"
    db.commit()
    _audit(db, user, "account.logout", "social_account", a.id)
    return _account(a)


@router.delete("/accounts/{account_id}", status_code=204, dependencies=write)
async def delete_account(
    account_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    a = _get(db, SocialAccount, account_id, "Account")
    await _not_in_use(account_id)
    posts = db.query(SocialPost).join(SocialDelivery).filter(SocialDelivery.account_id == a.id).all()
    db.query(SocialDelivery).filter(SocialDelivery.account_id == a.id).delete(synchronize_session=False)
    db.delete(a)
    db.flush()
    for p in posts:
        db.expire(p, ["deliveries"])
        if p.status == "scheduled" and not p.deliveries:
            p.status = "draft"
        refresh_post(p)
    db.commit()
    _audit(db, user, "account.delete", "social_account", account_id)
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Media
# ---------------------------------------------------------------------------
@router.post("/media", status_code=201, dependencies=write)
async def upload_media(request: Request, name: str = "file", user: User = Depends(require_platform_admin)):
    """Raw file body, streamed to disk (``body_limit`` lets this path through)."""
    folder = media_dir()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"{uuid.uuid4().hex}.part"
    size, head = 0, b""
    try:
        with open(tmp, "wb") as fh:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_MEDIA_BYTES:
                    raise HTTPException(status_code=413, detail="Files can be up to 95 MB")
                if len(head) < 16:
                    head += chunk[:16]
                await asyncio.to_thread(fh.write, chunk)
        ext = sniff_ext(head)
        if ext is None:
            raise HTTPException(status_code=415, detail="Use a JPG, PNG, GIF, WebP, MP4 or MOV file")
        media_id = f"{uuid.uuid4().hex}.{ext}"
        os.replace(tmp, folder / media_id)
    finally:
        tmp.unlink(missing_ok=True)
    kind = "video" if ext in ("mp4", "mov") else "image"
    return {"id": media_id, "kind": kind, "name": name[:200], "size": size}


@router.get("/media/{media_id}")
def get_media(media_id: str, user: User = Depends(require_platform_admin)):
    try:
        path = media_path(media_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="File not found")
    if not path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(
        path,
        media_type=MIME[media_id.rsplit(".", 1)[1]],
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"},
    )


def _media_items(ids: list[str], known: list[dict] | None) -> list[dict[str, Any]]:
    names = {m["id"]: m for m in known or []}
    items = []
    for media_id in dict.fromkeys(ids):
        try:
            path = media_path(media_id)
            size = path.stat().st_size
        except (ValueError, FileNotFoundError):
            raise HTTPException(status_code=422, detail="A media file is missing. Add it again.")
        kind = "video" if media_id.endswith((".mp4", ".mov")) else "image"
        items.append(names.get(media_id) or {"id": media_id, "kind": kind, "size": size})
    return items


def _drop_unused_media(db: Session, items: list[dict]) -> None:
    ids = {m["id"] for m in items}
    if not ids:
        return
    for (media,) in db.query(SocialPost.media).filter(SocialPost.media.isnot(None)):
        ids -= {m["id"] for m in media or []}
    for media_id in ids:
        media_path(media_id).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Posts
# ---------------------------------------------------------------------------
@router.get("/posts")
def list_posts(
    limit: int = 200, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    posts = (
        db.query(SocialPost)
        .options(selectinload(SocialPost.deliveries).options(defer(SocialDelivery.screenshot)))
        .order_by(SocialPost.id.desc())
        .limit(min(max(limit, 1), 500))
        .all()
    )
    return [_post(p) for p in posts]


def _apply(db: Session, p: SocialPost, body: PostIn) -> None:
    """Write the form to the post and check it if it is going out."""
    p.title = (body.title or "").strip() or None
    p.body = body.body.replace("\r\n", "\n")
    p.link = body.link
    p.media = _media_items(body.media, p.media)

    wanted: dict[int, str | None] = {t.account_id: t.body for t in body.targets}
    accounts = {a.id: a for a in db.query(SocialAccount).filter(SocialAccount.id.in_(wanted)).all()}
    if len(accounts) != len(wanted):
        raise HTTPException(status_code=422, detail="One of the accounts no longer exists")
    current = {d.account_id: d for d in p.deliveries}
    for account_id, d in current.items():
        if account_id not in wanted:
            p.deliveries.remove(d)
    for account_id, text in wanted.items():
        d = current.get(account_id)
        if d is None:
            d = SocialDelivery(account_id=account_id, status="pending", attempts=0)
            p.deliveries.append(d)
        d.body_override = text.replace("\r\n", "\n") if text is not None else None

    if body.action == "draft":
        p.status, p.scheduled_at = "draft", body.scheduled_at
        return
    if not wanted:
        raise HTTPException(status_code=422, detail="Pick at least one account")
    problems = []
    for d in p.deliveries:
        a = accounts[d.account_id]
        for problem in check_content(PLATFORMS[a.platform], delivery_text(p, d.body_override), p.title, p.media):
            problems.append(f"{a.name}: {problem}")
        if a.status != "connected":
            problems.append(f"{a.name}: log in first")
    if problems:
        raise HTTPException(status_code=422, detail=". ".join(problems))
    if body.action == "schedule":
        if body.scheduled_at is None:
            raise HTTPException(status_code=422, detail="Pick a date and time")
        if body.scheduled_at < now() - timedelta(minutes=2):
            raise HTTPException(status_code=422, detail="That time has passed")
        p.scheduled_at = body.scheduled_at
    else:
        p.scheduled_at = now()
    p.status = "scheduled"


@router.post("/posts", status_code=201, dependencies=write)
def create_post(body: PostIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    p = SocialPost(created_by=user.id, media=[])
    _apply(db, p, body)
    db.add(p)
    db.commit()
    _audit(db, user, f"post.{body.action}", "social_post", p.id)
    return _post(p)


def _editable(db: Session, post_id: int) -> SocialPost:
    """The post, with its deliveries locked so the publisher can't start mid-edit."""
    p = _get(db, SocialPost, post_id, "Post")
    rows = db.query(SocialDelivery).filter(SocialDelivery.post_id == p.id).with_for_update().populate_existing().all()
    if p.status not in EDITABLE or any(d.status != "pending" for d in rows):
        raise HTTPException(status_code=409, detail="This post has already started going out")
    return p


@router.put("/posts/{post_id}", dependencies=write)
def update_post(
    post_id: int, body: PostIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    p = _editable(db, post_id)
    before = list(p.media or [])
    _apply(db, p, body)
    db.commit()
    kept = {m["id"] for m in p.media or []}
    _drop_unused_media(db, [m for m in before if m["id"] not in kept])
    _audit(db, user, f"post.{body.action}", "social_post", p.id)
    return _post(p)


@router.post("/posts/{post_id}/cancel", dependencies=write)
def cancel_post(post_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    """Stop whatever has not gone out. An untouched post becomes a draft again."""
    p = _get(db, SocialPost, post_id, "Post")
    rows = db.query(SocialDelivery).filter(SocialDelivery.post_id == p.id).with_for_update().populate_existing().all()
    if p.status != "scheduled":
        raise HTTPException(status_code=409, detail="Only scheduled posts can be stopped")
    if all(d.status == "pending" for d in rows):
        p.status = "draft"
        for d in rows:
            d.attempts, d.detail = 0, None
    else:
        for d in rows:
            if d.status in ("pending", "waiting"):
                d.status, d.detail, d.finished_at = "failed", "Stopped before posting.", now()
        refresh_post(p)
    db.commit()
    _audit(db, user, "post.cancel", "social_post", p.id)
    return _post(p)


@router.delete("/posts/{post_id}", status_code=204, dependencies=write)
def delete_post(post_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    """Remove it from the hub. Nothing already published is taken down."""
    p = _get(db, SocialPost, post_id, "Post")
    rows = db.query(SocialDelivery).filter(SocialDelivery.post_id == p.id).with_for_update().populate_existing().all()
    if any(d.status == "running" for d in rows):
        raise HTTPException(status_code=409, detail="This post is going out right now")
    media = list(p.media or [])
    db.delete(p)
    db.commit()
    _drop_unused_media(db, media)
    _audit(db, user, "post.delete", "social_post", post_id)
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Deliveries
# ---------------------------------------------------------------------------
@router.post("/deliveries/{delivery_id}/retry", dependencies=write)
def retry_delivery(delivery_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    d = _get(db, SocialDelivery, delivery_id, "Post")
    if d.status not in ("failed", "unconfirmed"):
        raise HTTPException(status_code=409, detail="Only failed posts can be retried")
    if d.account.status != "connected":
        raise HTTPException(status_code=409, detail=f"Log in to {d.account.name} first")
    d.status, d.attempts, d.detail, d.finished_at, d.submitted_at = "pending", 0, None, None, None
    d.post.status, d.post.scheduled_at = "scheduled", now()
    db.commit()
    _audit(db, user, "delivery.retry", "social_delivery", d.id)
    return _post(d.post)


@router.post("/deliveries/{delivery_id}/resolve", dependencies=write)
def resolve_delivery(
    delivery_id: int, body: ResolveIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    """A person says whether it went out, after posting by hand or checking."""
    d = _get(db, SocialDelivery, delivery_id, "Post")
    if d.status not in ("waiting", "failed", "unconfirmed"):
        raise HTTPException(status_code=409, detail="This post does not need an answer")
    d.finished_at = now()
    if body.outcome == "published":
        d.status, d.detail = "published", None
        d.account.last_published_at = now()
    else:
        d.status, d.detail = "failed", "Marked as not posted."
    refresh_post(d.post)
    db.commit()
    _audit(db, user, "delivery.resolve", "social_delivery", d.id, outcome=body.outcome)
    return _post(d.post)


@router.get("/deliveries/{delivery_id}/screenshot")
def delivery_screenshot(delivery_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    d = _get(db, SocialDelivery, delivery_id, "Post")
    if not d.screenshot:
        raise HTTPException(status_code=404, detail="No screenshot")
    return Response(d.screenshot, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


# ---------------------------------------------------------------------------
# Live browser view
# ---------------------------------------------------------------------------
@router.post("/session", dependencies=write)
async def open_session(body: SessionIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    account_id = body.account_id
    if body.purpose == "finish":
        d = _get(db, SocialDelivery, body.delivery_id or 0, "Post")
        if d.status not in ("waiting", "failed", "unconfirmed"):
            raise HTTPException(status_code=409, detail="This post can't be finished by hand right now")
        account_id = d.account_id
    a = _get(db, SocialAccount, account_id or 0, "Account")
    payload = {"account_id": a.id, "purpose": body.purpose, "delivery_id": body.delivery_id}
    _audit(db, user, f"session.{body.purpose}", "social_account", a.id)
    return await _browser("POST", "/session", payload)


@router.delete("/session", dependencies=write)
async def close_session(user: User = Depends(require_platform_admin)):
    return await _browser("DELETE", "/session")


@router.post("/live-ticket", dependencies=write)
def live_ticket(user: User = Depends(require_platform_admin)):
    return {"ticket": make_ticket(user.id)}


def _ticket_user_ok(ticket: str) -> bool:
    user_id = read_ticket(ticket)
    if user_id is None:
        return False
    with SessionLocal() as db:
        user = db.get(User, user_id)
        try:
            return bool(user and user.is_active and user.is_admin and require_platform_admin(user))
        except HTTPException:
            return False


@router.websocket("/live")
async def live(ws: WebSocket, ticket: str = ""):
    """Relay between the dashboard and the browser service."""
    if not _ticket_user_ok(ticket):
        await ws.close(code=4401)
        return
    await ws.accept()
    url = browser_url().replace("http", "ws", 1) + "/live"
    code = 1011
    try:
        async with websockets.connect(
            url, additional_headers={"X-Social-Token": service_token()}, proxy=None, max_size=8 * 1024 * 1024
        ) as upstream:

            async def down() -> None:
                async for message in upstream:
                    if isinstance(message, bytes):
                        await ws.send_bytes(message)
                    else:
                        await ws.send_text(message)

            async def up() -> None:
                while True:
                    await upstream.send(await ws.receive_text())

            tasks = {asyncio.create_task(down()), asyncio.create_task(up())}
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            code = upstream.close_code or 1000
    except (OSError, websockets.WebSocketException) as exc:
        logger.warning("live view relay failed: %s", type(exc).__name__)
    except WebSocketDisconnect:
        return
    try:
        await ws.close(code=code if code in (1000, 4404) else 1011)
    except RuntimeError:
        pass
