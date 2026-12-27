"""Getting a password reset link to someone who can't sign in.

With SMTP set up (``EMAIL_SMTP_HOST``) the link is emailed. Without it, or if
sending fails, the request goes to the platform admins' message inbox, where an
admin creates the link and emails it by hand. Either way the link only ever
goes to the account's own address.
"""

from __future__ import annotations

import os
from datetime import timedelta
from typing import Any

from app.models import ContactMessage
from app.services import api_keys as key_service
from app.services import email as email_service

#: Set by the server only; the public contact form can't choose it.
RESET_TOPIC = "password_reset"
#: Longer than an emailed link, because a person has to pass it on.
ADMIN_LINK_TTL = timedelta(hours=24)


def reset_link(token: str) -> str:
    """The token sits after ``#`` so it never reaches server or proxy logs."""
    base = os.environ.get("FRONTEND_URL", "").strip().rstrip("/") or "http://localhost:3000"
    return f"{base}/reset-password#token={token}"


def email_body(token: str) -> str:
    return (
        "Someone asked to reset the password of your Skept account.\n\n"
        f"Choose a new password here: {reset_link(token)}\n\n"
        "The link works once and expires in 1 hour. If this wasn't you, ignore "
        "this email and your password stays the same.\n\n"
        f"Reset token: {token}\n"
    )


def ask_an_admin(db: Any, user: Any) -> None:
    """Add the request to the admin inbox, unless one is already waiting."""
    waiting = (
        db.query(ContactMessage.id)
        .filter(
            ContactMessage.topic == RESET_TOPIC,
            ContactMessage.email == user.email,
            ContactMessage.status == "new",
        )
        .first()
    )
    if waiting is None:
        db.add(
            ContactMessage(
                name=user.full_name,
                email=user.email,
                topic=RESET_TOPIC,
                message="Asked for a new password. Create a link and email it to this address.",
            )
        )
        db.commit()


def send_or_queue(db: Any, user: Any, token: str) -> None:
    """Email the link, or hand the request to the admins if that isn't possible."""
    sent = False
    try:
        result = email_service.send(
            to=user.email, subject="Reset your Skept password", body=email_body(token)
        )
        sent = bool((result or {}).get("sent"))
    except Exception:
        sent = False
    if not sent:
        ask_an_admin(db, user)


def admin_link(db: Any, user: Any) -> str:
    return reset_link(
        key_service.issue_auth_token(db, user.id, key_service.TOKEN_RESET_PASSWORD, ttl=ADMIN_LINK_TTL)
    )
