from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    project_id: int | None = None
    context: dict[str, Any] | None = None
    pinned: bool | None = None


class ConversationUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    context: dict[str, Any] | None = None
    project_id: int | None = None
    pinned: bool | None = None


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str | None = None
    project_id: int | None = None
    organization_id: int | None = None
    user_id: int | None = None
    context: dict[str, Any] | None = None
    pinned: bool = False
    author_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MessageCreate(BaseModel):
    role: str = Field(default="user", max_length=50)
    content: str | None = Field(default=None, max_length=20000)
    model_id: int | None = None
    provider_id: int | None = None


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: int
    role: str
    content: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    model_id: int | None = None
    provider_id: int | None = None
    execution_id: int | None = None
    # Who sent it, in a project several people work in.
    author_id: int | None = None
    author_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
