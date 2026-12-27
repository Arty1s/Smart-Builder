"""Website contact form, and the platform admins' inbox for it.

* ``POST /public/contact`` -- public, rate limited, stores the message.
* ``GET/PATCH/DELETE /admin/contact-messages`` -- platform admins only.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.orm import Session

from app.api.platform_analytics import require_platform_admin
from app.api.public import visitor_ip
from app.core.audit_hook import audit_event
from app.core.deps import csrf_protect, get_db
from app.models import ContactMessage, User
from app.services import password_reset
from app.services.rate_limit import check_rate_limit

router = APIRouter(tags=["contact"])

PER_VISITOR_PER_HOUR = 5
GLOBAL_PER_DAY = 500


class ContactIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    email: EmailStr = Field(max_length=255)
    topic: Literal["question", "account", "privacy", "business", "bug"] = "question"
    message: str = Field(min_length=10, max_length=5000)
    # Hidden on the form: people leave it empty, form-filling bots don't.
    website: str = Field(default="", max_length=200)

    @field_validator("name", "message")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() if v is not None else None

    @field_validator("message")
    @classmethod
    def _long_enough(cls, v: str) -> str:
        if len(v) < 10:
            raise ValueError("Message is too short")
        return v


class ContactUpdate(BaseModel):
    status: Literal["new", "done"]


def _read(row: ContactMessage) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "email": row.email,
        "topic": row.topic,
        "message": row.message,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.post("/public/contact", status_code=status.HTTP_201_CREATED)
def send_message(payload: ContactIn, request: Request, db: Session = Depends(get_db)) -> dict[str, bool]:
    check_rate_limit(f"public-contact:{visitor_ip(request)}", limit=PER_VISITOR_PER_HOUR, window_seconds=3600)
    if payload.website:
        return {"ok": True}
    check_rate_limit("public-contact:global", limit=GLOBAL_PER_DAY, window_seconds=86_400)
    db.add(
        ContactMessage(
            name=payload.name or None,
            email=str(payload.email),
            topic=payload.topic,
            message=payload.message,
        )
    )
    db.commit()
    return {"ok": True}


@router.get("/admin/contact-messages")
def list_messages(
    status_filter: Literal["new", "done"] | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    _user=Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = db.query(ContactMessage)
    if status_filter:
        q = q.filter(ContactMessage.status == status_filter)
    rows = q.order_by(ContactMessage.id.desc()).limit(limit).all()
    unread = db.query(ContactMessage).filter(ContactMessage.status == "new").count()
    return {"new_count": unread, "messages": [_read(r) for r in rows]}


def _load(db: Session, message_id: int) -> ContactMessage:
    row = db.get(ContactMessage, message_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Message not found")
    return row


@router.patch("/admin/contact-messages/{message_id}", dependencies=[Depends(csrf_protect)])
def update_message(
    message_id: int,
    payload: ContactUpdate,
    _user=Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _load(db, message_id)
    row.status = payload.status
    db.commit()
    db.refresh(row)
    return _read(row)


@router.post("/admin/contact-messages/{message_id}/reset-link", dependencies=[Depends(csrf_protect)])
def create_reset_link(
    message_id: int,
    admin=Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """One-time password link for a reset request, for the admin to email."""
    row = _load(db, message_id)
    if row.topic != password_reset.RESET_TOPIC:
        raise HTTPException(status_code=400, detail="This message isn't a password reset request")
    user = db.query(User).filter(User.email == row.email).first()
    if user is None or not user.is_active:
        raise HTTPException(status_code=404, detail="This account no longer exists or is disabled")
    link = password_reset.admin_link(db, user)
    audit_event(
        db,
        "auth.password_reset_link_created",
        user_id=admin.id,
        organization_id=user.organization_id,
        details={"for_user_id": user.id},
    )
    return {"link": link, "email": user.email, "expires_hours": 24}


@router.delete(
    "/admin/contact-messages/{message_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
def delete_message(message_id: int, _user=Depends(require_platform_admin), db: Session = Depends(get_db)):
    db.delete(_load(db, message_id))
    db.commit()
