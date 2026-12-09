from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class Competitor(str, Enum):
    CLAUDE = "claude"
    OPENAI_CODEX = "openai_codex"
    GEMINI = "gemini"
    OTHER = "other"


class Confidence(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EvidenceLevel(str, Enum):
    MEASURED = "MEASURED"
    VERIFIED_OFFICIAL = "VERIFIED_OFFICIAL"
    CALCULATED_ESTIMATE = "CALCULATED_ESTIMATE"
    OBSERVED = "OBSERVED"
    UNKNOWN = "UNKNOWN"


class AllowanceModel(str, Enum):
    MESSAGES = "messages"
    TOKENS = "tokens"
    WINDOWS = "windows"
    UNKNOWN = "unknown"


# ---------- Competitor prices ----------

class CompetitorPriceBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competitor: Competitor
    model_match: str | None = None
    input_per_1m_usd: float | None = None
    output_per_1m_usd: float | None = None
    cache_read_per_1m_usd: float | None = None
    reasoning_pricing_note: str | None = None
    source_url: HttpUrl | None = None
    verification_date: datetime | None = None
    confidence: Confidence = Confidence.MEDIUM
    is_current: bool = True
    notes: str | None = None


class CompetitorPriceCreate(CompetitorPriceBase):
    pass


class CompetitorPriceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competitor: Competitor | None = None
    model_match: str | None = None
    input_per_1m_usd: float | None = None
    output_per_1m_usd: float | None = None
    cache_read_per_1m_usd: float | None = None
    reasoning_pricing_note: str | None = None
    source_url: HttpUrl | None = None
    verification_date: datetime | None = None
    confidence: Confidence | None = None
    is_current: bool | None = None
    notes: str | None = None


class CompetitorPriceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    competitor: Competitor
    model_match: str | None = None
    input_per_1m_usd: float | None = None
    output_per_1m_usd: float | None = None
    cache_read_per_1m_usd: float | None = None
    reasoning_pricing_note: str | None = None
    source_url: HttpUrl | None = None
    verification_date: datetime | None = None
    confidence: Confidence
    is_current: bool = True
    notes: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CompetitorPriceHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    price_id: int
    competitor: str | None = None
    model_match: str | None = None
    input_per_1m_usd: float | None = None
    output_per_1m_usd: float | None = None
    cache_read_per_1m_usd: float | None = None
    reasoning_pricing_note: str | None = None
    source_url: HttpUrl | None = None
    verification_date: datetime | None = None
    confidence: str | None = None
    is_current: bool | None = None
    snapshot: dict[str, Any] | None = None
    changed_at: datetime | None = None
    change_source: str | None = None
    created_at: datetime | None = None


# ---------- Competitor subscriptions ----------

class CompetitorSubscriptionBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competitor: Competitor
    plan_name: str = Field(min_length=1)
    price_monthly_usd: float | None = None
    usage_limit_desc: str | None = None
    limit_window: str | None = None
    allowance_model: AllowanceModel = AllowanceModel.UNKNOWN
    source_url: HttpUrl | None = None
    verification_date: datetime | None = None
    evidence: EvidenceLevel = EvidenceLevel.UNKNOWN
    notes: str | None = None


class CompetitorSubscriptionCreate(CompetitorSubscriptionBase):
    pass


class CompetitorSubscriptionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competitor: Competitor | None = None
    plan_name: str | None = None
    price_monthly_usd: float | None = None
    usage_limit_desc: str | None = None
    limit_window: str | None = None
    allowance_model: AllowanceModel | None = None
    source_url: HttpUrl | None = None
    verification_date: datetime | None = None
    evidence: EvidenceLevel | None = None
    notes: str | None = None


class CompetitorSubscriptionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    competitor: Competitor
    plan_name: str
    price_monthly_usd: float | None = None
    usage_limit_desc: str | None = None
    limit_window: str | None = None
    allowance_model: AllowanceModel
    source_url: HttpUrl | None = None
    verification_date: datetime | None = None
    evidence: EvidenceLevel
    notes: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------- Efficiency / monthly reports ----------

class EfficiencyReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    id: int
    execution_id: int
    actual_cost_usd: float | None = None
    duration_s: float | None = None
    models_used: Any = None
    agents_used: Any = None
    validation_summary: Any = None
    counterfactuals: Any = None
    subscription_impacts: Any = None
    methodology_version: str | None = None
    routing_explanation: str | None = None
    is_demo: bool | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MonthlyReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    organization_id: int
    user_id: int | None = None
    year_month: str
    tasks_completed: int = 0
    models_used: Any = None
    total_cost_usd: float | None = None
    savings_vs_reference: Any = None
    aggregates: Any = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
