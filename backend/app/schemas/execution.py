from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ExecutionCreate(BaseModel):
    prompt: str = Field(min_length=1, max_length=20000)
    mode: str = Field(default="SINGLE", max_length=50)
    profile: str = Field(default="BALANCED", max_length=50)
    strategy: str | None = Field(default=None, max_length=100)
    manual_model: str | None = Field(default=None, max_length=200)
    project_id: int | None = None
    conversation_id: int | None = None
    budget: float | None = None
    # Phase 2 adaptive dispatch opt-ins. Both default to False so existing
    # clients keep the deterministic, non-adaptive pipeline.
    adaptive: bool = False
    hard_budget: bool = False
    metadata: dict[str, Any] | None = None


class ExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    mode: str
    profile: str
    prompt: str | None = None
    budget: float | None = None
    total_cost: float | None = None
    error: str | None = None
    routing_explanation: str | None = None
    project_id: int | None = None
    conversation_id: int | None = None
    organization_id: int | None = None
    user_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ExecutionEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_id: int
    event_type: str
    payload: dict[str, Any] | None = None
    sequence: int = 0
    created_at: datetime | None = None


class CancelResponse(BaseModel):
    id: int
    status: str
    cancelled: bool


class ApprovalRequest(BaseModel):
    """Tenant decision on a paused adaptive revision. Never auto-approved."""

    approved: bool


class ApprovalResponse(BaseModel):
    id: int
    status: str
    approved: bool
    requeued: bool
    plan_version: int | None = None
    reason: str | None = None
