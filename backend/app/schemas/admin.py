from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class EntitlementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    organization_id: int | None = None
    user_id: int | None = None
    tier: str
    allowed_modes: list[str] | None = None
    limits: dict[str, Any] | None = None


class EntitlementUpdate(BaseModel):
    tier: str | None = None
    allowed_modes: list[str] | None = None
    limits: dict[str, Any] | None = None
    organization_id: int | None = None
    user_id: int | None = None


class LimitsRead(BaseModel):
    limits: dict[str, Any] = {}


class LimitsUpdate(BaseModel):
    limits: dict[str, Any] = Field(default_factory=dict)
    organization_id: int | None = None
    user_id: int | None = None


class HealthRead(BaseModel):
    status: str = "ok"
    db: str = "ok"
    details: dict[str, Any] | None = None


class BenchmarkTriggerRequest(BaseModel):
    suite_id: int | None = None
    model_id: int | None = None
    category: str | None = None


class BenchmarkTriggerResponse(BaseModel):
    status: str = "queued"
    run_id: int | None = None
    message: str | None = None


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int | None = None
    user_id: int | None = None
    action: str
    resource_type: str | None = None
    resource_id: str | None = None
    details: dict[str, Any] | None = None
    ip_address: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class OrgUsageSpend(BaseModel):
    total_cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    record_count: int = 0


class OrgUsageRead(BaseModel):
    organization_id: int
    spend: OrgUsageSpend
    caps: dict[str, Any] = {}
    entitlements: list[EntitlementRead] = []
    usage_by_model: list[dict[str, Any]] = []
