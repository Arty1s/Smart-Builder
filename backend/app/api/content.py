"""Website blog, patch notes and newsletter.

* ``/public/blog``, ``/public/media`` and ``/public/newsletter``: what visitors use.
* ``/admin/content``: platform admins write here, from the social hub.

Patch notes start from the changes that shipped (``app.social.updates``). Making
drafts from them never publishes, sends or posts anything.
"""
from __future__ import annotations

import re
import secrets
import unicodedata
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.platform_analytics import require_platform_admin
from app.api.public import visitor_ip
from app.api.social import drop_unused_media
from app.core.deps import csrf_protect, get_db
from app.models import (
    Newsletter,
    NewsletterSend,
    NewsletterSubscriber,
    ShippedUpdate,
    SiteArticle,
    SocialAccount,
    SocialDelivery,
    SocialPost,
    User,
)
from app.services import email
from app.services.audit import log_event
from app.services.rate_limit import check_rate_limit
from app.social import newsletter as mail
from app.social import updates
from app.social.store import MIME, media_path, now, utc

router = APIRouter(tags=["content"])
write = [Depends(csrf_protect)]
ADMIN = "/admin/content"

PER_VISITOR_PER_HOUR = 5
SIGNUPS_PER_DAY = 1000
CONFIRM_AGAIN_AFTER = timedelta(minutes=15)
# A send whose last recipient is older than this was cut off, e.g. by a restart.
SEND_STALLED_AFTER = timedelta(minutes=5)


def _iso(value) -> str | None:
    return utc(value).isoformat() if value else None


def _get(db: Session, model, key: int, name: str):
    row = db.get(model, key)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{name} not found")
    return row


def _audit(db: Session, user: User, action: str, kind: str, key: int) -> None:
    log_event(db, action=f"content.{action}", actor_user_id=user.id, resource_type=kind, resource_id=str(key))


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
def _live(db: Session):
    return db.query(SiteArticle).filter(SiteArticle.status == "published", SiteArticle.published_at <= now())


def _card(a: SiteArticle) -> dict[str, Any]:
    return {
        "kind": a.kind,
        "slug": a.slug,
        "title": a.title,
        "summary": a.summary,
        "cover": a.cover,
        "published_at": _iso(a.published_at),
        "updated_at": _iso(a.updated_at),
    }


@router.get("/public/blog")
def public_articles(db: Session = Depends(get_db)):
    rows = _live(db).order_by(SiteArticle.published_at.desc(), SiteArticle.id.desc()).limit(200)
    return [_card(a) for a in rows]


@router.get("/public/blog/{slug}")
def public_article(slug: str, db: Session = Depends(get_db)):
    a = _live(db).filter(SiteArticle.slug == slug).first()
    if a is None:
        raise HTTPException(status_code=404, detail="Article not found")
    return {**_card(a), "body": a.body}


@router.get("/public/media/{media_id}")
def public_media(media_id: str, db: Session = Depends(get_db)):
    """Only files used by something public: a live article or a newsletter."""
    used = any(media_id in (m or []) for (m,) in _live(db).with_entities(SiteArticle.media)) or (
        # Any newsletter, so that a test copy shows its images too.
        db.query(Newsletter.id).filter(Newsletter.body.contains(media_id, autoescape=True)).first() is not None
    )
    try:
        path = media_path(media_id)
    except ValueError:
        used = False
    if not used or not path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(
        path,
        media_type=MIME[media_id.rsplit(".", 1)[1]],
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=3600"},
    )


class SignupIn(BaseModel):
    email: EmailStr = Field(max_length=255)
    # Hidden on the form: people leave it empty, form-filling bots don't.
    website: str = Field(default="", max_length=200)


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=64)


def _ask_to_confirm(db: Session, s: NewsletterSubscriber) -> bool:
    if not mail.send_confirmation(s.email, s.token):
        return False
    s.asked_at = now()
    db.commit()
    return True


@router.post("/public/newsletter")
def sign_up(body: SignupIn, request: Request, db: Session = Depends(get_db)):
    """Always answers the same, so it can't be used to find out who is on the list."""
    check_rate_limit(f"newsletter:{visitor_ip(request)}", limit=PER_VISITOR_PER_HOUR, window_seconds=3600)
    if body.website:
        return {"ok": True}
    check_rate_limit("newsletter:global", limit=SIGNUPS_PER_DAY, window_seconds=86_400)
    address = str(body.email).lower()
    s = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.email == address).first()
    if s is None:
        s = NewsletterSubscriber(email=address, status="pending", token=secrets.token_urlsafe(32))
        db.add(s)
        try:
            db.commit()
        except IntegrityError:  # the same address, twice at once
            db.rollback()
            return {"ok": True}
    if s.status == "unsubscribed":
        s.status = "pending"
        db.commit()
    if s.status == "pending" and (s.asked_at is None or utc(s.asked_at) < now() - CONFIRM_AGAIN_AFTER):
        _ask_to_confirm(db, s)
    return {"ok": True}


def _by_token(db: Session, token: str) -> NewsletterSubscriber:
    s = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.token == token).first()
    if s is None:
        raise HTTPException(status_code=404, detail="This link is no longer valid")
    return s


@router.post("/public/newsletter/confirm")
def confirm(body: TokenIn, db: Session = Depends(get_db)):
    s = _by_token(db, body.token)
    if s.status == "unsubscribed":
        raise HTTPException(status_code=404, detail="This link is no longer valid")
    if s.status == "pending":
        s.status, s.confirmed_at = "subscribed", now()
        db.commit()
    return {"ok": True}


@router.post("/public/newsletter/unsubscribe")
def unsubscribe(token: str, db: Session = Depends(get_db)):
    """The token is in the query because mail apps call this address themselves."""
    s = _by_token(db, token)
    if s.status != "unsubscribed":
        s.status, s.unsubscribed_at = "unsubscribed", now()
        db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Articles
# ---------------------------------------------------------------------------
class ArticleIn(BaseModel):
    kind: Literal["post", "update"] = "post"
    title: str = Field(min_length=1, max_length=200)
    slug: str = Field(default="", max_length=120)
    summary: str = Field(default="", max_length=400)
    body: str = Field(default="", max_length=100_000)
    cover: str | None = Field(default=None, max_length=64)
    action: Literal["draft", "publish"] = "draft"
    # With "publish": when it goes live. Empty means now, or keeps the current date.
    publish_at: AwareDatetime | None = None

    @field_validator("title", "summary")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


def slugify(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.replace("’", "'")).encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"(?<=[a-z])'(?=[a-z])", "", plain)
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:100].strip("-") or "post"


def _free_slug(db: Session, wanted: str, own_id: int | None) -> str:
    slug, n = wanted, 2
    while db.query(SiteArticle.id).filter(SiteArticle.slug == slug, SiteArticle.id != (own_id or 0)).first():
        slug, n = f"{wanted}-{n}", n + 1
    return slug


def _article(a: SiteArticle) -> dict[str, Any]:
    return {**_card(a), "id": a.id, "body": a.body, "status": a.status, "created_at": _iso(a.created_at)}


def _apply(db: Session, a: SiteArticle, body: ArticleIn) -> None:
    if not body.title:
        raise HTTPException(status_code=422, detail="Add a title")
    if body.action == "publish" and not body.body.strip():
        raise HTTPException(status_code=422, detail="Write something first")
    media = list(dict.fromkeys([body.cover] * bool(body.cover) + mail.MEDIA_REF.findall(body.body)))
    for media_id in media:
        try:
            found = media_path(media_id).exists()
        except ValueError:
            found = False
        if not found:
            raise HTTPException(status_code=422, detail="An image is missing. Add it again.")
    a.kind, a.title, a.summary, a.body, a.cover, a.media = (
        body.kind, body.title, body.summary, body.body, body.cover or None, media,
    )
    # A published article keeps its address unless someone changes it on purpose.
    if body.slug or not a.slug:
        a.slug = _free_slug(db, slugify(body.slug or body.title), a.id)
    if body.action == "publish":
        if body.publish_at or a.status != "published":
            a.published_at = body.publish_at or now()
        a.status = "published"
    else:
        a.status = "draft"


@router.get(f"{ADMIN}/articles")
def list_articles(user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    return [_article(a) for a in db.query(SiteArticle).order_by(SiteArticle.id.desc()).limit(300)]


@router.post(f"{ADMIN}/articles", status_code=201, dependencies=write)
def create_article(body: ArticleIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    a = SiteArticle(created_by=user.id)
    _apply(db, a, body)
    db.add(a)
    db.commit()
    _audit(db, user, f"article.{body.action}", "site_article", a.id)
    return _article(a)


@router.put(f"{ADMIN}/articles/{{article_id}}", dependencies=write)
def update_article(
    article_id: int, body: ArticleIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    a = _get(db, SiteArticle, article_id, "Article")
    before = list(a.media or [])
    _apply(db, a, body)
    db.commit()
    drop_unused_media(db, [{"id": m} for m in before])
    _audit(db, user, f"article.{body.action}", "site_article", a.id)
    return _article(a)


@router.delete(f"{ADMIN}/articles/{{article_id}}", status_code=204, dependencies=write)
def delete_article(article_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    a = _get(db, SiteArticle, article_id, "Article")
    media = list(a.media or [])
    db.delete(a)
    db.commit()
    drop_unused_media(db, [{"id": m} for m in media])
    _audit(db, user, "article.delete", "site_article", article_id)
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Drafts for the other channels
# ---------------------------------------------------------------------------
Channel = Literal["newsletter", "social"]


class ShareIn(BaseModel):
    channels: list[Channel] = Field(min_length=1)


def _share(db: Session, user: User, a: SiteArticle, channels: list[Channel]) -> dict[str, int]:
    """Newsletter and social post drafts that carry an article's text."""
    link = f"{mail.site_url()}/blog/{a.slug}"
    made: dict[str, int] = {}
    if "newsletter" in channels:
        parts = [f"# {a.title}", a.body.strip() or a.summary, f"[Read it on the website]({link})"]
        n = Newsletter(
            subject=a.title, preview=a.summary[:200], body="\n\n".join(p for p in parts if p),
            status="draft", created_by=user.id,
        )
        db.add(n)
        db.flush()
        made["newsletter"] = n.id
    if "social" in channels:
        p = SocialPost(
            title=a.title[:100], body="\n\n".join(x for x in (a.title, a.summary, link) if x), link=link,
            media=[{"id": a.cover, "kind": "image"}] if a.cover else [], status="draft", created_by=user.id,
        )
        p.deliveries = [
            SocialDelivery(account_id=i, status="pending") for (i,) in db.query(SocialAccount.id).order_by(SocialAccount.id)
        ]
        db.add(p)
        db.flush()
        made["social"] = p.id
    return made


@router.post(f"{ADMIN}/articles/{{article_id}}/share", status_code=201, dependencies=write)
def share_article(
    article_id: int, body: ShareIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    made = _share(db, user, _get(db, SiteArticle, article_id, "Article"), body.channels)
    db.commit()
    return made


# ---------------------------------------------------------------------------
# Patch notes
# ---------------------------------------------------------------------------
class DraftIn(BaseModel):
    numbers: list[int] = Field(min_length=1, max_length=50)
    title: str = Field(min_length=1, max_length=200)
    channels: list[Channel] = []


@router.get(f"{ADMIN}/updates")
def list_updates(user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    rows = db.query(ShippedUpdate).order_by(ShippedUpdate.shipped_at.desc()).limit(200)
    return [
        {"number": u.number, "title": u.title, "details": u.details, "shipped_at": _iso(u.shipped_at), "used": u.used_at is not None}
        for u in rows
    ]


@router.post(f"{ADMIN}/updates/sync", dependencies=write)
def sync_updates(user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    # GitHub allows 60 anonymous requests an hour for the whole server.
    check_rate_limit("updates-sync", limit=30, window_seconds=3600)
    try:
        return {"new": updates.sync(db)}
    except updates.SyncError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post(f"{ADMIN}/updates/draft", status_code=201, dependencies=write)
def draft_patch_note(body: DraftIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    rows = (
        db.query(ShippedUpdate).filter(ShippedUpdate.number.in_(body.numbers)).order_by(ShippedUpdate.shipped_at.desc()).all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Update not found")
    a = SiteArticle(
        kind="update", title=body.title.strip(), slug=_free_slug(db, slugify(body.title), None), media=[],
        body="\n".join(f"- {u.title}" for u in rows), status="draft", created_by=user.id,
    )
    db.add(a)
    db.flush()
    for u in rows:
        u.used_at = now()
    made = _share(db, user, a, body.channels) if body.channels else {}
    db.commit()
    _audit(db, user, "update.draft", "site_article", a.id)
    return {"article": a.id, **made}


# ---------------------------------------------------------------------------
# Newsletter
# ---------------------------------------------------------------------------
class NewsletterIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    preview: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=100_000)
    action: Literal["draft", "schedule"] = "draft"
    scheduled_at: AwareDatetime | None = None

    @field_validator("subject", "preview")
    @classmethod
    def _one_line(cls, v: str) -> str:
        return " ".join(v.split())  # a line break would end the email header


def _issue(n: Newsletter, sent: int) -> dict[str, Any]:
    stalled = n.status == "sending" and utc(n.updated_at) < now() - SEND_STALLED_AFTER
    return {
        "id": n.id,
        "subject": n.subject,
        "preview": n.preview,
        "body": n.body,
        "status": "stopped" if stalled else n.status,
        "scheduled_at": _iso(n.scheduled_at),
        "sent_at": _iso(n.sent_at),
        "created_at": _iso(n.created_at),
        "sent_count": sent,
    }


def _sent_count(db: Session, newsletter_id: int) -> int:
    return db.query(NewsletterSend).filter(NewsletterSend.newsletter_id == newsletter_id).count()


@router.get(f"{ADMIN}/newsletters")
def newsletters(user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    sent = dict(db.query(NewsletterSend.newsletter_id, func.count()).group_by(NewsletterSend.newsletter_id).all())
    people = dict(db.query(NewsletterSubscriber.status, func.count()).group_by(NewsletterSubscriber.status).all())
    unasked = db.query(NewsletterSubscriber).filter(
        NewsletterSubscriber.status == "pending", NewsletterSubscriber.asked_at.is_(None)
    )
    return {
        "email_ready": email.configured(),
        "subscribers": {"subscribed": people.get("subscribed", 0), "pending": people.get("pending", 0), "unasked": unasked.count()},
        "newsletters": [_issue(n, sent.get(n.id, 0)) for n in db.query(Newsletter).order_by(Newsletter.id.desc()).limit(200)],
    }


def _write_issue(n: Newsletter, body: NewsletterIn) -> None:
    if not body.subject:
        raise HTTPException(status_code=422, detail="Add a subject")
    if body.action == "schedule":
        if not body.scheduled_at or body.scheduled_at <= now():
            raise HTTPException(status_code=422, detail="Pick a time in the future")
        if not body.body.strip():
            raise HTTPException(status_code=422, detail="Write something first")
    n.subject, n.preview, n.body = body.subject, body.preview, body.body
    n.status = "scheduled" if body.action == "schedule" else "draft"
    n.scheduled_at = body.scheduled_at if body.action == "schedule" else None


@router.post(f"{ADMIN}/newsletters", status_code=201, dependencies=write)
def create_newsletter(body: NewsletterIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    n = Newsletter(created_by=user.id)
    _write_issue(n, body)
    db.add(n)
    db.commit()
    return _issue(n, 0)


@router.put(f"{ADMIN}/newsletters/{{newsletter_id}}", dependencies=write)
def update_newsletter(
    newsletter_id: int, body: NewsletterIn, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    n = _get(db, Newsletter, newsletter_id, "Newsletter")
    if n.status not in ("draft", "scheduled"):
        raise HTTPException(status_code=409, detail="This newsletter already started going out")
    _write_issue(n, body)
    db.commit()
    return _issue(n, 0)


@router.delete(f"{ADMIN}/newsletters/{{newsletter_id}}", status_code=204, dependencies=write)
def delete_newsletter(newsletter_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    n = _get(db, Newsletter, newsletter_id, "Newsletter")
    if n.status not in ("draft", "scheduled"):
        raise HTTPException(status_code=409, detail="This newsletter already started going out")
    db.delete(n)
    db.commit()
    return Response(status_code=204)


def _email_ready() -> None:
    if not email.configured():
        raise HTTPException(status_code=409, detail="Email is not set up yet, so nothing can be sent")


@router.post(f"{ADMIN}/newsletters/{{newsletter_id}}/test", dependencies=write)
def test_newsletter(newsletter_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    """One copy to the person asking."""
    _email_ready()
    if not mail.send_one(_get(db, Newsletter, newsletter_id, "Newsletter"), user.email, "test"):
        raise HTTPException(status_code=502, detail="The email server did not accept it")
    return {"sent_to": user.email}


@router.post(f"{ADMIN}/newsletters/{{newsletter_id}}/send", dependencies=write)
def send_newsletter(
    newsletter_id: int, tasks: BackgroundTasks, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)
):
    _email_ready()
    n = _get(db, Newsletter, newsletter_id, "Newsletter")
    if not n.body.strip():
        raise HTTPException(status_code=422, detail="Write something first")
    if not db.query(NewsletterSubscriber).filter(NewsletterSubscriber.status == "subscribed").count():
        raise HTTPException(status_code=409, detail="Nobody has confirmed their address yet")
    # One statement, so two people pressing Send at once start it only once.
    started = db.execute(
        update(Newsletter)
        .where(
            Newsletter.id == newsletter_id,
            or_(
                Newsletter.status.in_(("draft", "scheduled", "stopped")),
                (Newsletter.status == "sending") & (Newsletter.updated_at < now() - SEND_STALLED_AFTER),
            ),
        )
        .values(status="sending", updated_at=now())
        .execution_options(synchronize_session=False)
    )
    db.commit()
    if not started.rowcount:
        raise HTTPException(status_code=409, detail="This newsletter is already going out or was sent")
    _audit(db, user, "newsletter.send", "newsletter", newsletter_id)
    tasks.add_task(mail.send_issue, newsletter_id)
    db.refresh(n)
    return _issue(n, _sent_count(db, newsletter_id))


@router.get(f"{ADMIN}/subscribers")
def list_subscribers(user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    rows = db.query(NewsletterSubscriber).order_by(NewsletterSubscriber.id.desc()).limit(1000)
    return [{"id": s.id, "email": s.email, "status": s.status, "created_at": _iso(s.created_at)} for s in rows]


@router.delete(f"{ADMIN}/subscribers/{{subscriber_id}}", status_code=204, dependencies=write)
def delete_subscriber(subscriber_id: int, user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    """For a request to erase someone's data."""
    db.delete(_get(db, NewsletterSubscriber, subscriber_id, "Subscriber"))
    db.commit()
    _audit(db, user, "subscriber.delete", "newsletter_subscriber", subscriber_id)
    return Response(status_code=204)


@router.post(f"{ADMIN}/subscribers/ask", dependencies=write)
def ask_waiting(user: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    """Confirmation emails for people who signed up before email was set up."""
    _email_ready()
    waiting = (
        db.query(NewsletterSubscriber)
        .filter(NewsletterSubscriber.status == "pending", NewsletterSubscriber.asked_at.is_(None))
        .order_by(NewsletterSubscriber.id)
        .limit(100)
        .all()
    )
    asked = 0
    for s in waiting:
        if not _ask_to_confirm(db, s):
            break
        asked += 1
    return {"asked": asked}
