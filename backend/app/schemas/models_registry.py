from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ModelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider_id: int
    name: str = Field(max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    is_enabled: bool = True
    is_verified: bool = False
    context_window: int | None = None
    max_output_tokens: int | None = None
    supports_tools: bool = False
    supports_vision: bool = False
    extra: dict[str, Any] | None = None
    organization_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ModelCreate(BaseModel):
    provider_id: int
    name: str = Field(min_length=1, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    is_enabled: bool = True
    context_window: int | None = None
    max_output_tokens: int | None = None
    supports_tools: bool = False
    supports_vision: bool = False
    extra: dict[str, Any] | None = None


class ModelUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    is_enabled: bool | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    supports_tools: bool | None = None
    supports_vision: bool | None = None
    extra: dict[str, Any] | None = None


class ModelTestResponse(BaseModel):
    ok: bool
    model_id: int
    latency_ms: float | None = None
    error: str | None = None
