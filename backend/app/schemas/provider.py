from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="openai-compatible", max_length=100)
    base_url: str | None = Field(default=None, max_length=2048)
    api_key: str | None = Field(default=None, max_length=4096)
    is_enabled: bool = True
    is_healthy: bool = True
    is_mock: bool = False
    extra: dict[str, Any] | None = None
    organization_id: int | None = None


class ProviderUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=100)
    base_url: str | None = Field(default=None, max_length=2048)
    api_key: str | None = Field(default=None, max_length=4096)
    is_enabled: bool | None = None
    is_healthy: bool | None = None
    extra: dict[str, Any] | None = None


class ProviderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: str
    base_url: str | None = None
    is_enabled: bool = True
    is_healthy: bool = True
    is_mock: bool = False
    extra: dict[str, Any] | None = None
    organization_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @field_validator("extra", mode="before")
    @classmethod
    def _redact_extra(cls, v):
        if v is None:
            return v
        try:
            from app.core.security import redact_dict

            return redact_dict(v)
        except Exception:
            return v


class ProviderTestResponse(BaseModel):
    healthy: bool
    models_count: int = 0
    error: str | None = None
    is_mock: bool = False
