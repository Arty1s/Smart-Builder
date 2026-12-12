"""TaskProfile contract for Intelligent Router v3 (Team A).

Strict pydantic model describing *what the user asked for* in routing terms.
Produced by :mod:`app.services.analyzer` (``analyze_profile``) and consumed by
:mod:`app.services.strategy` and :mod:`app.services.router`.

Unknown values are never invented: every field is either measured from the
prompt by deterministic heuristics or an explicit default documented below.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskDomain(str, Enum):
    SOFTWARE = "software"
    DEBUGGING = "debugging"
    SECURITY = "security"
    MATH = "math"
    DATA = "data"
    RESEARCH = "research"
    BUSINESS = "business"
    MARKETING = "marketing"
    COPYWRITING = "copywriting"
    CREATIVE = "creative"
    TRANSLATION = "translation"
    DESIGN = "design"
    MEDIA = "media"
    DOCUMENTS = "documents"
    GENERAL = "general"
    MULTI = "multi"


class PrivacyLevel(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"


class Sensitivity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class StrategyMode(str, Enum):
    SINGLE = "SINGLE"
    SAME_MODEL_MULTI = "SAME_MODEL_MULTI"
    MULTI_MODEL_MULTI = "MULTI_MODEL_MULTI"
    AUTO = "AUTO"


KNOWN_MODALITIES: frozenset[str] = frozenset(
    {"text", "image", "pdf", "document", "audio", "video", "code", "url"}
)

#: Canonical routing vocabulary (analyzer benchmark categories) per domain.
DOMAIN_TO_CATEGORY: dict[str, str] = {
    "software": "coding",
    "debugging": "coding",
    "security": "safety",
    "math": "math",
    "data": "reasoning",
    "research": "knowledge",
    "business": "general",
    "marketing": "instruction_following",
    "copywriting": "instruction_following",
    "creative": "instruction_following",
    "translation": "translation",
    "design": "instruction_following",
    "media": "general",
    "documents": "summarization",
    "general": "general",
    "multi": "general",
}

#: Reverse map used when only a benchmark category is known (e.g. router
#: fallback).  Lossy by nature — analyzer domain lexicons are authoritative.
CATEGORY_TO_DOMAIN: dict[str, str] = {
    "coding": "software",
    "math": "math",
    "structured_output": "documents",
    "reasoning": "data",
    "instruction_following": "creative",
    "knowledge": "research",
    "summarization": "documents",
    "extraction": "data",
    "translation": "translation",
    "tool_use": "software",
    "long_context": "documents",
    "safety": "security",
    "general": "general",
    "chat": "general",
}

BUDGET_BY_COMPLEXITY: dict[int, float] = {
    1: 0.05,
    2: 0.15,
    3: 0.50,
    4: 1.50,
    5: 3.00,
}

_ALL_DOMAINS = {member.value for member in TaskDomain}


def _clean_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip().lower() for part in value.replace(",", " ").split() if part.strip()]
    if isinstance(value, Mapping):
        return [str(k).strip().lower() for k, v in value.items() if v]
    if isinstance(value, (list, tuple, set, frozenset)):
        out: list[str] = []
        for item in value:
            text = str(item).strip().lower()
            if text and text not in out:
                out.append(text)
        return out
    text = str(value).strip().lower()
    return [text] if text else []


class TaskProfile(BaseModel):
    """Strict, fully-populated routing profile for one user request."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
        populate_by_name=True,
    )

    intent: str = Field(min_length=1, max_length=500)
    primary_domain: TaskDomain = TaskDomain.GENERAL
    secondary_domains: list[TaskDomain] = Field(default_factory=list)
    complexity: int = Field(ge=1, le=5)
    deliverable: str = Field(min_length=1, max_length=500)
    required_capabilities: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    input_modalities: list[str] = Field(default_factory=lambda: ["text"])
    output_modality: str = "text"
    context_tokens_estimate: int = Field(ge=0, default=0)
    reasoning_requirement: float = Field(ge=0.0, le=1.0, default=0.5)
    accuracy_requirement: float = Field(ge=0.0, le=1.0, default=0.5)
    creativity_requirement: float = Field(ge=0.0, le=1.0, default=0.2)
    freshness_required: bool = False
    privacy_level: PrivacyLevel = PrivacyLevel.PUBLIC
    latency_sensitivity: Sensitivity = Sensitivity.LOW
    budget_sensitivity: Sensitivity = Sensitivity.LOW
    decomposable: bool = False
    needs_validation: bool = False
    needs_clarification: bool = False
    risk_level: RiskLevel = RiskLevel.LOW
    recommended_strategy: StrategyMode = StrategyMode.SINGLE
    classification_source: str = "deterministic"
    classification_cost_usd: float = Field(ge=0.0, default=0.0)

    @field_validator("primary_domain", mode="before")
    @classmethod
    def _normalize_primary(cls, v: Any) -> TaskDomain:
        if isinstance(v, TaskDomain):
            return v
        token = str(getattr(v, "value", v)).strip().lower().replace("-", "_")
        try:
            return TaskDomain(token)
        except ValueError as exc:
            raise ValueError(f"unknown task domain: {v!r}") from exc

    @field_validator("secondary_domains", mode="before")
    @classmethod
    def _normalize_secondary(cls, v: Any) -> list[TaskDomain]:
        domains: list[TaskDomain] = []
        for token in _clean_str_list(v):
            try:
                domain = TaskDomain(token.replace("-", "_"))
            except ValueError as exc:
                raise ValueError(f"unknown task domain: {token!r}") from exc
            if domain not in domains:
                domains.append(domain)
        return domains

    @field_validator("privacy_level", mode="before")
    @classmethod
    def _normalize_privacy(cls, v: Any) -> PrivacyLevel:
        if isinstance(v, PrivacyLevel):
            return v
        token = str(getattr(v, "value", v)).strip().lower()
        try:
            return PrivacyLevel(token)
        except ValueError as exc:
            raise ValueError(f"unknown privacy_level: {v!r}") from exc

    @field_validator("latency_sensitivity", "budget_sensitivity", mode="before")
    @classmethod
    def _normalize_sensitivity(cls, v: Any) -> Sensitivity:
        if isinstance(v, Sensitivity):
            return v
        token = str(getattr(v, "value", v)).strip().lower()
        try:
            return Sensitivity(token)
        except ValueError as exc:
            raise ValueError(f"unknown sensitivity: {v!r}") from exc

    @field_validator("risk_level", mode="before")
    @classmethod
    def _normalize_risk(cls, v: Any) -> RiskLevel:
        if isinstance(v, RiskLevel):
            return v
        token = str(getattr(v, "value", v)).strip().lower()
        try:
            return RiskLevel(token)
        except ValueError as exc:
            raise ValueError(f"unknown risk_level: {v!r}") from exc

    @field_validator("recommended_strategy", mode="before")
    @classmethod
    def _normalize_strategy(cls, v: Any) -> StrategyMode:
        if isinstance(v, StrategyMode):
            return v
        token = str(getattr(v, "value", v)).strip().upper()
        try:
            return StrategyMode(token)
        except ValueError as exc:
            raise ValueError(f"unknown recommended_strategy: {v!r}") from exc

    @field_validator("required_capabilities", "required_tools", mode="before")
    @classmethod
    def _normalize_tokens(cls, v: Any) -> list[str]:
        return _clean_str_list(v)

    @field_validator("input_modalities", mode="before")
    @classmethod
    def _normalize_modalities(cls, v: Any) -> list[str]:
        modalities = _clean_str_list(v) or ["text"]
        for modality in modalities:
            if modality not in KNOWN_MODALITIES:
                raise ValueError(f"unknown modality: {modality!r}")
        return modalities

    @field_validator("output_modality", mode="before")
    @classmethod
    def _normalize_output_modality(cls, v: Any) -> str:
        token = str(v).strip().lower()
        if token not in KNOWN_MODALITIES:
            raise ValueError(f"unknown output_modality: {v!r}")
        return token

    def domain_count(self) -> int:
        """Distinct non-general domains covered by this profile.

        ``multi`` as a primary counts as two (it is only assigned when two
        lexicons fire strongly).
        """
        if self.primary_domain == TaskDomain.MULTI:
            return max(2, len({d for d in self.secondary_domains if d != TaskDomain.GENERAL}))
        domains = {self.primary_domain} | set(self.secondary_domains)
        domains.discard(TaskDomain.GENERAL)
        return max(1, len(domains)) if domains else 1

    def to_router_dict(self) -> dict[str, Any]:
        """Compatibility mapping consumable as a ``TaskAnalysis`` payload."""
        category = DOMAIN_TO_CATEGORY.get(self.primary_domain.value, "general")
        caps = [c for c in self.required_capabilities if c]
        tools = [t for t in self.required_tools if t]
        modalities = set(self.input_modalities)
        return {
            "intent": self.intent,
            "task_category": category,
            "complexity": self.complexity,
            "required_capabilities": caps,
            "required_tools": tools,
            "expected_deliverable": self.deliverable,
            "context_tokens_estimate": self.context_tokens_estimate,
            "execution_budget_usd": BUDGET_BY_COMPLEXITY[self.complexity],
            "needs_clarification": self.needs_clarification,
            "recommended_mode": self.recommended_strategy.value,
            "decomposable": self.decomposable,
            "needs_research": bool(
                self.freshness_required
                or self.primary_domain
                in (TaskDomain.RESEARCH, TaskDomain.DATA, TaskDomain.DOCUMENTS)
            ),
            "needs_tools": bool(tools),
            "needs_multimodal": bool(modalities & {"image", "video", "audio"}),
            "classification_tokens_estimate": 0,
            "classification_cost_usd": self.classification_cost_usd,
            "classification_source": self.classification_source,
        }


__all__ = [
    "TaskDomain",
    "PrivacyLevel",
    "Sensitivity",
    "RiskLevel",
    "StrategyMode",
    "KNOWN_MODALITIES",
    "DOMAIN_TO_CATEGORY",
    "CATEGORY_TO_DOMAIN",
    "BUDGET_BY_COMPLEXITY",
    "TaskProfile",
]
