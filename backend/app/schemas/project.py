from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1)
    description: str | None = None
    instructions: str | None = None
    organization_id: int | None = None
    type: str = "general"
    icon: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    instructions: str | None = None
    type: str | None = None
    is_favorite: bool | None = None
    is_archived: bool | None = None
    icon: str | None = None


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
    created_at: datetime | None = None
    updated_at: datetime | None = None


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1)
    path: str | None = None
    config: dict[str, Any] | None = None
    project_id: int | None = None


class WorkspaceUpdate(BaseModel):
    name: str | None = None
    path: str | None = None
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