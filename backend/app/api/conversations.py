from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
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


@router.get("", response_model=list[ConversationRead])
def list_conversations(user=Depends(get_current_user), db: Session = Depends(get_db)):
    orgs = user_org_ids(db, user)
    q = db.query(Conversation)
    q = scope_query_orgs(q, Conversation, orgs)
    return q.order_by(Conversation.id.desc()).all()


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
    db.commit()
    db.refresh(conv)
    return conv


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_conversation(db, conversation_id, user)
    db.delete(conv)
    db.commit()
    return None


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
