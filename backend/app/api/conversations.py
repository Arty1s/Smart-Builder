from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api._tenant import (
    get_conversation,
    get_model,
    get_provider,
    get_project,
    primary_org_id,
    resolve_org_id,
    scope_query_orgs,
    user_org_ids,
)
from app.core.deps import get_current_user, get_db
from app.models import Conversation, Message
from app.schemas.conversation import (
    ConversationCreate,
    ConversationRead,
    ConversationUpdate,
    MessageCreate,
    MessageRead,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


class ConversationMove(BaseModel):
    project_id: int | None = None


@router.get("", response_model=list[ConversationRead])
def list_conversations(
    q: str | None = Query(default=None, alias="search"),
    project_id: int | None = Query(default=None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    orgs = user_org_ids(db, user)
    query = db.query(Conversation)
    query = scope_query_orgs(query, Conversation, orgs)
    if project_id is not None:
        query = query.filter(Conversation.project_id == project_id)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(Conversation.title.ilike(like))
    return query.order_by(Conversation.pinned.desc(), Conversation.id.desc()).offset(offset).limit(limit).all()


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(payload: ConversationCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    project = None
    if payload.project_id is not None:
        project = get_project(db, payload.project_id, user)
    if project is not None and project.organization_id is not None:
        org_id = project.organization_id
    else:
        org_id = primary_org_id(db, user)
    conv = Conversation(
        title=payload.title,
        project_id=payload.project_id,
        context=payload.context,
        pinned=bool(payload.pinned) if payload.pinned is not None else False,
        organization_id=org_id,
        user_id=getattr(user, "id", None),
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


@router.get("/{conversation_id}", response_model=ConversationRead)
def get_conversation_route(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return get_conversation(db, conversation_id, user)


@router.patch("/{conversation_id}", response_model=ConversationRead)
def update_conversation(conversation_id: int, payload: ConversationUpdate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_conversation(db, conversation_id, user)
    if payload.title is not None:
        conv.title = payload.title
    if payload.context is not None:
        conv.context = payload.context
    if payload.project_id is not None:
        if payload.project_id == 0:
            conv.project_id = None
        else:
            get_project(db, payload.project_id, user)
            conv.project_id = payload.project_id
    if payload.pinned is not None:
        conv.pinned = bool(payload.pinned)
    db.commit()
    db.refresh(conv)
    return conv


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_conversation(db, conversation_id, user)
    db.delete(conv)
    db.commit()
    return None


@router.post("/{conversation_id}/pin", response_model=ConversationRead)
def pin_conversation(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_conversation(db, conversation_id, user)
    conv.pinned = True
    db.commit()
    db.refresh(conv)
    return conv


@router.post("/{conversation_id}/unpin", response_model=ConversationRead)
def unpin_conversation(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_conversation(db, conversation_id, user)
    conv.pinned = False
    db.commit()
    db.refresh(conv)
    return conv


@router.post("/{conversation_id}/move", response_model=ConversationRead)
def move_conversation(
    conversation_id: int,
    payload: ConversationMove | None = None,
    project_id: int | None = Query(default=None),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = get_conversation(db, conversation_id, user)
    pid = project_id
    if payload is not None and payload.project_id is not None:
        pid = payload.project_id
    try:
        pid = int(pid) if pid is not None else None
    except (TypeError, ValueError):
        pid = None
    if pid is None or pid == 0:
        conv.project_id = None
    else:
        get_project(db, pid, user)
        conv.project_id = pid
    db.commit()
    db.refresh(conv)
    return conv


@router.get("/{conversation_id}/messages", response_model=list[MessageRead])
def list_messages(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_conversation(db, conversation_id, user)
    return db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.asc()).all()


@router.post("/{conversation_id}/messages", response_model=MessageRead, status_code=status.HTTP_201_CREATED)
def create_message(conversation_id: int, payload: MessageCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_conversation(db, conversation_id, user)
    if payload.model_id is not None:
        get_model(db, payload.model_id, user)
    if payload.provider_id is not None:
        get_provider(db, payload.provider_id, user)
    msg = Message(
        conversation_id=conv.id,
        role=payload.role,
        content=payload.content,
        model_id=payload.model_id,
        provider_id=payload.provider_id,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg
