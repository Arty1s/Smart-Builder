from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10000)
    instructions: str | None = Field(default=None, max_length=10000)
    organization_id: int | None = None
    type: str = Field(default="general", max_length=50)
    icon: str | None = Field(default=None, max_length=100)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=10000)
    instructions: str | None = Field(default=None, max_length=10000)
    type: str | None = Field(default=None, max_length=50)
    is_favorite: bool | None = None
    is_archived: bool | None = None
    icon: str | None = Field(default=None, max_length=100)


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None = None
    instructions: str | None = None
    organization_id: int | None = None
    user_id: int | None = None
    type: str = "general"
    is_favorite: bool = False
    is_archived: bool = False
    icon: str | None = None
    thumbnail_artifact_id: int | None = None
    # What the person asking may do: owner, editor or viewer.
    role: str = "owner"
    owner_name: str | None = None
    member_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    path: str | None = Field(default=None, max_length=1000)
    config: dict[str, Any] | None = None
    project_id: int | None = None


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    path: str | None = Field(default=None, max_length=1000)
    config: dict[str, Any] | None = None


class WorkspaceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    path: str | None = None
    config: dict[str, Any] | None = None
    organization_id: int | None = None
    project_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None