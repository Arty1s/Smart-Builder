"""Project collaborators and public share links.

* ``/projects/{id}/members`` and ``/projects/{id}/invites`` -- the owner invites
  people by link. There is no email server, so the app never sends the link itself.
* ``/invites/{token}`` -- what the invited person sees, and accepting it.
* ``/shares`` -- create, update, list and switch off public links.
* ``/public/shares/{token}`` -- what anyone with a public link can read.

A share link never serves stored code as a page on this site's address: previews are
returned as JSON and the frontend runs them in a sandboxed frame.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api._tenant import (
    get_artifact,
    get_conversation,
    get_project,
    primary_org_id,
    project_role,
    user_org_ids,
)
from app.api.artifacts import artifact_data
from app.api.platform_analytics import require_platform_admin
from app.api.public import visitor_ip
from app.core.audit_hook import audit_event
from app.core.deps import get_current_user, get_db
from app.models import Artifact, Execution, Message, Project, ProjectInvite, ProjectMember, ShareLink, User
from app.services import project_files as pf
from app.services.people import display_name
from app.services.rate_limit import check_rate_limit
from app.services.storage import get_storage

router = APIRouter(tags=["sharing"])

INVITE_DAYS = 7
MAX_PEOPLE = 50  # collaborators plus open invites, per project
MAX_CONTENT = 1_000_000  # characters of code in one preview link
MAX_INLINE_FILE = 300_000  # bytes of a text file shown on its page; the rest is download only

Role = Literal["viewer", "editor"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return _utc(value).isoformat() if value else None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _missing(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=what)


# ---------------------------------------------------------------------------
# Collaborators
# ---------------------------------------------------------------------------
class InviteIn(BaseModel):
    role: Role = "editor"
    # When given, only an account with this address can use the link.
    email: EmailStr | None = None


class RoleIn(BaseModel):
    role: Role


def _open_invites(db: Session, project_id: int) -> list[ProjectInvite]:
    return (
        db.query(ProjectInvite)
        .filter(
            ProjectInvite.project_id == project_id,
            ProjectInvite.accepted_at.is_(None),
            ProjectInvite.expires_at > _now(),
        )
        .order_by(ProjectInvite.id.desc())
        .all()
    )


@router.get("/projects/{project_id}/members")
def list_members(project_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    project = get_project(db, project_id, user, "viewer")
    role = project_role(db, project, user)
    is_owner = role == "owner"
    owner = db.get(User, project.user_id) if project.user_id else None
    rows = (
        db.query(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .filter(ProjectMember.project_id == project.id)
        .order_by(ProjectMember.id)
        .all()
    )
    return {
        "role": role,
        "owner": {"user_id": owner.id, "name": display_name(owner)} if owner else None,
        "members": [
            {
                "user_id": u.id,
                "name": display_name(u),
                # Collaborators see each other's names, not their addresses.
                "email": u.email if is_owner or u.id == user.id else None,
                "role": m.role,
                "joined_at": _iso(m.created_at),
            }
            for m, u in rows
        ],
        "invites": [
            {"id": i.id, "role": i.role, "email": i.email, "expires_at": _iso(i.expires_at)}
            for i in (_open_invites(db, project.id) if is_owner else [])
        ],
    }


@router.post("/projects/{project_id}/invites", status_code=status.HTTP_201_CREATED)
def create_invite(
    project_id: int, payload: InviteIn, user=Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project = get_project(db, project_id, user)
    people = db.query(ProjectMember).filter(ProjectMember.project_id == project.id).count()
    if people + len(_open_invites(db, project.id)) >= MAX_PEOPLE:
        raise HTTPException(status_code=409, detail=f"A project can have up to {MAX_PEOPLE} collaborators and open invites")
    token = secrets.token_urlsafe(32)
    invite = ProjectInvite(
        project_id=project.id,
        token_hash=_hash(token),
        role=payload.role,
        email=str(payload.email).lower() if payload.email else None,
        created_by=user.id,
        expires_at=_now() + timedelta(days=INVITE_DAYS),
    )
    db.add(invite)
    db.commit()
    audit_event(
        db, "project.invite", user_id=user.id, organization_id=project.organization_id,
        resource_type="project", resource_id=project.id, details={"role": payload.role},
    )
    # The only time the link can be read.
    return {
        "id": invite.id, "role": invite.role, "email": invite.email,
        "expires_at": _iso(invite.expires_at), "path": f"/join/{token}",
    }


@router.delete("/projects/{project_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_invite(project_id: int, invite_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    get_project(db, project_id, user)
    row = db.query(ProjectInvite).filter(ProjectInvite.id == invite_id, ProjectInvite.project_id == project_id).first()
    if row is None:
        raise _missing("Invite not found")
    db.delete(row)
    db.commit()


def _member(db: Session, project_id: int, user_id: int) -> ProjectMember:
    row = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
        .first()
    )
    if row is None:
        raise _missing("Collaborator not found")
    return row


@router.patch("/projects/{project_id}/members/{user_id}")
def change_role(
    project_id: int, user_id: int, payload: RoleIn, user=Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project = get_project(db, project_id, user)
    row = _member(db, project_id, user_id)
    row.role = payload.role
    db.commit()
    audit_event(
        db, "project.member_role", user_id=user.id, organization_id=project.organization_id,
        resource_type="project", resource_id=project.id, details={"member": user_id, "role": payload.role},
    )
    return {"user_id": user_id, "role": row.role}


@router.delete("/projects/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(project_id: int, user_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    """The owner removes someone, or a collaborator leaves."""
    project = get_project(db, project_id, user, "viewer" if user_id == user.id else "owner")
    db.delete(_member(db, project_id, user_id))
    db.commit()
    audit_event(
        db, "project.member_removed", user_id=user.id, organization_id=project.organization_id,
        resource_type="project", resource_id=project.id, details={"member": user_id},
    )


def _invite(db: Session, token: str) -> tuple[ProjectInvite, Project]:
    row = (
        db.query(ProjectInvite, Project)
        .join(Project, Project.id == ProjectInvite.project_id)
        .filter(ProjectInvite.token_hash == _hash(token))
        .first()
    )
    if row is None:
        raise _missing("This invite link doesn't work. Ask for a new one.")
    return row[0], row[1]


@router.get("/invites/{token}")
def read_invite(token: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    check_rate_limit(f"invite:{visitor_ip(request)}", limit=60, window_seconds=60)
    invite, project = _invite(db, token)
    inviter = db.get(User, invite.created_by) if invite.created_by else None
    state = "used" if invite.accepted_at else "expired" if _utc(invite.expires_at) <= _now() else "open"
    return {
        "project": project.name if state == "open" else None,
        "invited_by": display_name(inviter) if inviter and state == "open" else None,
        "role": invite.role,
        "state": state,
        "for_one_address": invite.email is not None,
    }


@router.post("/invites/{token}/accept")
def accept_invite(token: str, user=Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    invite, project = _invite(db, token)
    if project_role(db, project, user) is not None:
        return {"project_id": project.id}  # already in; the link stays good for someone else
    if invite.email and invite.email != (user.email or "").lower():
        raise HTTPException(status_code=403, detail="This invite is for a different email address")
    # One link, one person, even if two people press the button at once.
    claimed = db.execute(
        update(ProjectInvite)
        .where(ProjectInvite.id == invite.id, ProjectInvite.accepted_at.is_(None), ProjectInvite.expires_at > _now())
        .values(accepted_at=_now())
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=410, detail="This invite was already used or has expired. Ask for a new one.")
    project_id, org_id, role = project.id, project.organization_id, invite.role
    db.add(ProjectMember(project_id=project_id, user_id=user.id, role=role))
    try:
        db.commit()
    except IntegrityError:  # the same person, twice at once
        db.rollback()
        return {"project_id": project_id}
    audit_event(
        db, "project.member_joined", user_id=user.id, organization_id=org_id,
        resource_type="project", resource_id=project_id, details={"role": role},
    )
    return {"project_id": project_id}


# ---------------------------------------------------------------------------
# Public links
# ---------------------------------------------------------------------------
class ShareIn(BaseModel):
    kind: Literal["chat", "preview", "file", "artifact"]
    title: str | None = Field(default=None, max_length=200)
    conversation_id: int | None = None
    project_id: int | None = None
    project_file_id: int | None = None
    artifact_id: int | None = None
    content: str | None = Field(default=None, max_length=MAX_CONTENT)
    language: Literal["html", "svg", "jsx"] | None = None


class ShareUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=MAX_CONTENT)
    language: Literal["html", "svg", "jsx"] | None = None


def _share(row: ShareLink) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "title": row.title,
        "path": f"/s/{row.token}",
        "views": row.views,
        "project_id": row.project_id,
        "conversation_id": row.conversation_id,
        "artifact_id": row.artifact_id,
        "project_file_id": row.project_file_id,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _active(db: Session):
    return db.query(ShareLink).filter(ShareLink.revoked_at.is_(None))


def _last_message(db: Session, conversation_id: int) -> int:
    row = (
        db.query(Message.id)
        .filter(Message.conversation_id == conversation_id, Message.role.in_(("user", "assistant")))
        .order_by(Message.id.desc())
        .first()
    )
    if row is None:
        raise HTTPException(status_code=400, detail="There is nothing in this chat to share yet")
    return row[0]


def _project_file(db: Session, project_id: int, file_id: int):
    pf.ensure_table(db)
    row = db.execute(
        select(pf.project_files).where(pf.project_files.c.id == file_id, pf.project_files.c.project_id == project_id)
    ).first()
    return row._mapping if row else None


@router.post("/shares", status_code=status.HTTP_201_CREATED)
def create_share(payload: ShareIn, user=Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    row = ShareLink(kind=payload.kind, created_by=user.id, token=secrets.token_urlsafe(24), views=0)
    same = _active(db).filter(ShareLink.kind == payload.kind, ShareLink.created_by == user.id)
    title = (payload.title or "").strip()

    if payload.kind in ("chat", "preview") and payload.conversation_id is not None:
        conv = get_conversation(db, payload.conversation_id, user, "editor")
        row.conversation_id, row.project_id, row.organization_id = conv.id, conv.project_id, conv.organization_id
        title = title or (conv.title or "").strip()

    if payload.kind == "chat":
        if row.conversation_id is None:
            raise HTTPException(status_code=400, detail="Choose a chat to share")
        last = _last_message(db, row.conversation_id)
        existing = same.filter(ShareLink.conversation_id == row.conversation_id).first()
        if existing is not None:
            # Sharing again moves the same link forward to the newest message.
            existing.upto_message_id, existing.title = last, title or existing.title
            existing.updated_at = _now()
            db.commit()
            return _share(existing)
        row.upto_message_id = last
    elif payload.kind == "preview":
        if not (payload.content or "").strip() or payload.language is None:
            raise HTTPException(status_code=400, detail="There is nothing to preview")
        if row.conversation_id is None:
            row.organization_id = primary_org_id(db, user)
            if payload.project_id is not None:
                project = get_project(db, payload.project_id, user, "editor")
                row.project_id, row.organization_id = project.id, project.organization_id
        row.content, row.language = payload.content, payload.language
    elif payload.kind == "file":
        if payload.project_id is None or payload.project_file_id is None:
            raise HTTPException(status_code=400, detail="Choose a file to share")
        project = get_project(db, payload.project_id, user, "editor")
        file = _project_file(db, project.id, payload.project_file_id)
        if file is None:
            raise _missing("File not found")
        existing = same.filter(
            ShareLink.project_id == project.id, ShareLink.project_file_id == payload.project_file_id
        ).first()
        if existing is not None:
            return _share(existing)
        row.project_id, row.organization_id, row.project_file_id = project.id, project.organization_id, file["id"]
        title = title or file["name"]
    else:
        if payload.artifact_id is None:
            raise HTTPException(status_code=400, detail="Choose an artifact to share")
        art = get_artifact(db, payload.artifact_id, user, "editor")
        existing = same.filter(ShareLink.artifact_id == art.id).first()
        if existing is not None:
            return _share(existing)
        row.artifact_id, row.organization_id = art.id, primary_org_id(db, user)
        run = db.get(Execution, art.execution_id) if art.execution_id else None
        if run is not None:
            row.project_id, row.organization_id = run.project_id, run.organization_id
        title = title or art.name

    row.title = (title or "Shared from Skept")[:255]
    db.add(row)
    db.commit()
    audit_event(
        db, "share.create", user_id=user.id, organization_id=row.organization_id,
        resource_type="share", resource_id=row.id, details={"kind": row.kind},
    )
    return _share(row)


@router.get("/shares")
def list_shares(
    project_id: int | None = None,
    conversation_id: int | None = None,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Links this person can switch off: their own, and any made from what they own."""
    q = _active(db).filter(
        or_(ShareLink.created_by == user.id, ShareLink.organization_id.in_(sorted(user_org_ids(db, user))))
    )
    if project_id is not None:
        q = q.filter(ShareLink.project_id == project_id)
    if conversation_id is not None:
        q = q.filter(ShareLink.conversation_id == conversation_id)
    return [_share(r) for r in q.order_by(ShareLink.id.desc()).limit(200)]


def _mine(db: Session, share_id: int, user: Any) -> ShareLink:
    row = _active(db).filter(ShareLink.id == share_id).first()
    if row is None or (row.created_by != user.id and row.organization_id not in user_org_ids(db, user)):
        raise _missing("Link not found")
    return row


@router.patch("/shares/{share_id}")
def update_share(
    share_id: int, payload: ShareUpdate, user=Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Put a newer version behind the same preview link."""
    row = _mine(db, share_id, user)
    # Someone who lost access to the project can switch their link off, but not change it.
    if row.project_id is not None:
        get_project(db, row.project_id, user, "editor")
    if payload.content is not None:
        if row.kind != "preview" or payload.language is None:
            raise HTTPException(status_code=400, detail="Only a preview can be updated")
        row.content, row.language = payload.content, payload.language
    if payload.title and payload.title.strip():
        row.title = payload.title.strip()
    db.commit()
    return _share(row)


@router.delete("/shares/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_share(share_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    row = _mine(db, share_id, user)
    row.revoked_at = _now()
    row.content = None
    db.commit()
    audit_event(
        db, "share.revoke", user_id=user.id, organization_id=row.organization_id,
        resource_type="share", resource_id=row.id,
    )


@router.delete("/admin/shares/{token}", status_code=status.HTTP_204_NO_CONTENT)
def take_down(token: str, user=Depends(require_platform_admin), db: Session = Depends(get_db)) -> None:
    """Platform admins can take down a reported page."""
    row = _active(db).filter(ShareLink.token == token).first()
    if row is None:
        raise _missing("Link not found")
    row.revoked_at = _now()
    row.content = None
    db.commit()
    audit_event(
        db, "share.takedown", user_id=user.id, organization_id=row.organization_id,
        resource_type="share", resource_id=row.id,
    )


def _public(db: Session, token: str, request: Request) -> ShareLink:
    check_rate_limit(f"share:{visitor_ip(request)}", limit=120, window_seconds=60)
    row = _active(db).filter(ShareLink.token == token).first()
    if row is None:
        raise _missing("This link was switched off or never existed")
    return row


def _shared_file(db: Session, row: ShareLink) -> tuple[str, str, bytes]:
    """Name, stored type and bytes of the file behind a link."""
    try:
        if row.kind == "file":
            file = _project_file(db, row.project_id, row.project_file_id)
            if file is not None:
                return file["name"], file["content_type"] or "", get_storage().get(file["storage_key"])
        elif row.kind == "artifact":
            art = db.get(Artifact, row.artifact_id)
            data = artifact_data(art) if art is not None else None
            if data is not None:
                return art.name, art.content_type or "", data
    except Exception:
        pass
    raise _missing("This file isn't available any more")


@router.get("/public/shares/{token}")
def read_share(token: str, request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _public(db, token, request)
    response.headers["Cache-Control"] = "no-store"  # switching a link off takes effect at once
    out: dict[str, Any] = {"kind": row.kind, "title": row.title, "updated_at": _iso(row.updated_at)}
    if row.kind == "chat":
        rows = (
            db.query(Message.id, Message.role, Message.content)
            .filter(
                Message.conversation_id == row.conversation_id,
                Message.id <= (row.upto_message_id or 0),
                Message.role.in_(("user", "assistant")),
            )
            .order_by(Message.id)
            .all()
        )
        out["messages"] = [{"id": i, "role": role, "content": content or ""} for i, role, content in rows]
    elif row.kind == "preview":
        out.update(content=row.content, language=row.language)
    else:
        name, content_type, data = _shared_file(db, row)
        text = None
        if len(data) <= MAX_INLINE_FILE and not content_type.startswith(("image/", "application/pdf")):
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                pass
        out["file"] = {"name": name, "content_type": content_type, "size": len(data), "text": text}
    # Counting a view must not look like an edit, so updated_at stays as it is.
    db.execute(
        update(ShareLink)
        .where(ShareLink.id == row.id)
        .values(views=ShareLink.views + 1, updated_at=ShareLink.updated_at)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return out


@router.get("/public/shares/{token}/download")
def download_share(token: str, request: Request, db: Session = Depends(get_db)) -> Response:
    row = _public(db, token, request)
    name, content_type, data = _shared_file(db, row)
    return Response(
        content=data,
        media_type=pf.safe_serve_content_type(content_type or "application/octet-stream"),
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name.split('/')[-1])}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
