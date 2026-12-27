"""Newsletter emails: the confirmation, and sending an issue to every subscriber."""
from __future__ import annotations

import logging
import os
import re
from html import escape

from markdown_it import MarkdownIt

from app.db import SessionLocal
from app.models import Newsletter, NewsletterSend, NewsletterSubscriber
from app.services import email
from app.social.store import now

logger = logging.getLogger("app.social.newsletter")

# After this many failures in a row the mail server is the problem, not the addresses.
MAX_FAILURES = 5
MEDIA_REF = re.compile(r"\bmedia:([0-9a-f]{32}\.[a-z0-9]{3,4})\b")

# Raw HTML in the text is shown as text, and unsafe links are dropped.
_markdown = MarkdownIt("commonmark", {"html": False}).enable("table")


def site_url() -> str:
    """The website's address, for links in emails and drafts."""
    explicit = os.getenv("FRONTEND_URL", "").strip().rstrip("/")
    domain = os.getenv("DOMAIN", "").strip().strip("/")
    return explicit or (f"https://{domain}" if domain else "http://localhost:3000")


def unsubscribe_url(token: str) -> str:
    return f"{site_url()}/newsletter?unsubscribe={token}"


def render(issue: Newsletter, token: str) -> tuple[str, str]:
    """The plain text and HTML versions for one reader."""
    link = unsubscribe_url(token)
    body = MEDIA_REF.sub(rf"{site_url()}/api/public/media/\1", issue.body)
    why = "You get this because you signed up for the Skept newsletter."
    text = f"{body}\n\n--\n{why}\nUnsubscribe: {link}\n"
    content = _markdown.render(body).replace("<img ", '<img style="max-width:100%;height:auto" ')
    html = (
        '<!doctype html><html><body style="margin:0;background:#f4f6fb">'
        f'<div style="display:none;max-height:0;overflow:hidden">{escape(issue.preview)}</div>'
        '<div style="max-width:600px;margin:0 auto;padding:32px 24px;background:#fff;color:#1b2436;'
        'font:16px/1.6 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif">'
        f"{content}"
        '<p style="margin-top:40px;padding-top:16px;border-top:1px solid #dfe4ef;font-size:13px;color:#5c677d">'
        f'{why} <a href="{escape(link)}" style="color:#5c677d">Unsubscribe</a></p>'
        "</div></body></html>"
    )
    return text, html


def send_one(issue: Newsletter, address: str, token: str) -> bool:
    text, html = render(issue, token)
    headers = {
        "List-Unsubscribe": f"<{site_url()}/api/public/newsletter/unsubscribe?token={token}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }
    return bool(email.send(address, issue.subject, text, html=html, headers=headers)["sent"])


def send_confirmation(address: str, token: str) -> bool:
    link = f"{site_url()}/newsletter?confirm={token}"
    text = (
        "Someone, hopefully you, asked for the Skept newsletter at this address.\n\n"
        f"To get it, confirm here: {link}\n\n"
        "If it wasn't you, ignore this email and you won't hear from us.\n"
    )
    return bool(email.send(address, "Confirm your Skept newsletter", text)["sent"])


def send_issue(newsletter_id: int) -> None:
    """Send to every subscriber who hasn't had this issue. Safe to run again after a stop."""
    failures = 0
    with SessionLocal() as db:
        issue = db.get(Newsletter, newsletter_id)
        if issue is None or issue.status != "sending":
            return
        done = db.query(NewsletterSend.subscriber_id).filter(NewsletterSend.newsletter_id == newsletter_id)
        waiting = [
            i for (i,) in db.query(NewsletterSubscriber.id)
            .filter(NewsletterSubscriber.status == "subscribed", NewsletterSubscriber.id.notin_(done))
            .order_by(NewsletterSubscriber.id)
        ]
        missed = 0
        for subscriber_id in waiting:
            reader = db.get(NewsletterSubscriber, subscriber_id, populate_existing=True)
            if reader is None or reader.status != "subscribed":
                continue  # unsubscribed while this was running
            record = NewsletterSend(newsletter_id=newsletter_id, subscriber_id=subscriber_id, sent_at=now())
            db.add(record)
            issue.updated_at = now()  # shows that sending is still alive
            db.commit()
            if send_one(issue, reader.email, reader.token):
                failures = 0
                continue
            db.delete(record)
            db.commit()
            missed += 1
            failures += 1
            if failures >= MAX_FAILURES:
                break
        issue.status = "stopped" if missed else "sent"
        if not missed:
            issue.sent_at = now()
        db.commit()
        logger.info("newsletter %s: %s, %s missed", newsletter_id, issue.status, missed)
