from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import apply_tenant_scope, get_current_user, get_db
from app.models import Conversation, Message
from app.schemas.conversation import (
    ConversationCreate,
    ConversationRead,
    ConversationUpdate,
    MessageCreate,
    MessageRead,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _get_conversation(db, conv_id, user):
    q = apply_tenant_scope(db.query(Conversation).filter(Conversation.id == conv_id), Conversation, user)
    obj = q.first()
    if not obj:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return obj


@router.get("", response_model=list[ConversationRead])
def list_conversations(user=Depends(get_current_user), db: Session = Depends(get_db)):
    q = apply_tenant_scope(db.query(Conversation), Conversation, user)
    return q.order_by(Conversation.id.desc()).all()


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(payload: ConversationCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = Conversation(
        title=payload.title,
        project_id=payload.project_id,
        context=payload.context,
        organization_id=getattr(user, "organization_id", None),
        user_id=getattr(user, "id", None),
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


@router.get("/{conversation_id}", response_model=ConversationRead)
def get_conversation(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _get_conversation(db, conversation_id, user)


@router.patch("/{conversation_id}", response_model=ConversationRead)
def update_conversation(conversation_id: int, payload: ConversationUpdate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = _get_conversation(db, conversation_id, user)
    if payload.title is not None:
        conv.title = payload.title
    if payload.context is not None:
        conv.context = payload.context
    db.commit()
    db.refresh(conv)
    return conv


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = _get_conversation(db, conversation_id, user)
    db.delete(conv)
    db.commit()
    return None


@router.get("/{conversation_id}/messages", response_model=list[MessageRead])
def list_messages(conversation_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = _get_conversation(db, conversation_id, user)
    return db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.asc()).all()


@router.post("/{conversation_id}/messages", response_model=MessageRead, status_code=status.HTTP_201_CREATED)
def create_message(conversation_id: int, payload: MessageCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conv = _get_conversation(db, conversation_id, user)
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
