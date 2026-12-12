"""Capability / policy eligibility filtering for router candidates.

Every rejection carries a *specific* reason string so the decision receipt can
explain it.  Budget checks use measured prices only: a model without known
pricing is **not** rejected on budget -- the assumption is flagged on
``profile.extra["assumptions"]`` instead of being silently zero-filled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

try:  # package import (normal application path)
    from .model_profile import ModelProfile
except ImportError:  # pragma: no cover - direct-file import in unit tests
    from model_profile import ModelProfile  # type: ignore

__all__ = ["Rejection", "filter_eligible"]

#: Token assumptions mirror ``ranking``'s defaults; they are an explicit
#: estimate for the cost floor, never a claim about a measured request.
ASSUMED_INPUT_TOKENS = 2000
ASSUMED_OUTPUT_TOKENS = 800
BUDGET_ASSUMPTION = "budget check skipped: pricing unknown"


@dataclass
class Rejection:
    model_id: int
    name: str
    reasons: list[str] = field(default_factory=list)


def _fmt_tokens(value: int) -> str:
    value = int(value)
    if value > 0 and value % 1000 == 0:
        return f"{value // 1000}k"
    return str(value)


def _fmt_usd(value: float) -> str:
    return f"{value:g}"


def _flag_assumption(profile: ModelProfile, text: str) -> None:
    assumptions = profile.extra.setdefault("assumptions", [])
    if isinstance(assumptions, list) and text not in assumptions:
        assumptions.append(text)


def _budget_estimate(profile: ModelProfile) -> float | None:
    if profile.input_cost is None or profile.output_cost is None:
        return None
    return (
        ASSUMED_INPUT_TOKENS / 1_000_000 * float(profile.input_cost)
        + ASSUMED_OUTPUT_TOKENS / 1_000_000 * float(profile.output_cost)
    )


def _provider_matches(profile: ModelProfile, allowed: Iterable[Any]) -> bool:
    for value in allowed:
        if isinstance(value, int) and not isinstance(value, bool):
            if profile.provider_id == value:
                return True
        else:
            text = str(value).strip()
            if text == profile.provider_name or text == str(profile.provider_id):
                return True
    return False


def filter_eligible(
    profiles: Iterable[ModelProfile],
    *,
    required_capabilities: Sequence[str] = (),
    required_modalities: Sequence[str] = (),
    min_context: int = 0,
    need_tools: bool = False,
    need_streaming: bool = False,
    need_structured: bool = False,
    budget: float | None = None,
    allowed_model_ids: Iterable[int] | None = None,
    allowed_providers: Iterable[Any] | None = None,
    allow_statuses: Sequence[str] = ("active", "experimental", "degraded"),
) -> tuple[list[ModelProfile], list[Rejection]]:
    """Partition ``profiles`` into eligible candidates and explicit rejections."""
    allowed_ids = set(allowed_model_ids) if allowed_model_ids is not None else None
    allowed_providers_set = set(allowed_providers) if allowed_providers is not None else None
    permitted_statuses = {str(status).lower() for status in allow_statuses}

    eligible: list[ModelProfile] = []
    rejected: list[Rejection] = []

    for profile in profiles:
        reasons: list[str] = []

        if not profile.enabled:
            reasons.append("model disabled")
        if not profile.healthy:
            if profile.extra.get("provider_enabled") is False:
                reasons.append("provider disabled")
            else:
                reasons.append("provider unhealthy")

        status = str(profile.status).lower()
        if status not in permitted_statuses:
            if status == "deprecated":
                reasons.append("status deprecated")
            elif status == "disabled":
                reasons.append("status disabled")
            else:
                reasons.append(f"status {status} not allowed")

        if allowed_ids is not None and profile.model_id not in allowed_ids:
            reasons.append("model not allowed")
        if allowed_providers_set is not None and not _provider_matches(
            profile, allowed_providers_set
        ):
            reasons.append("provider not allowed")

        for capability in required_capabilities:
            if capability not in profile.capabilities:
                reasons.append(f"missing capability: {capability}")
        for modality in required_modalities:
            if modality not in profile.modalities:
                reasons.append(f"missing modality: {modality}")

        if min_context:
            context = profile.context_window
            if context is None or context < min_context:
                reasons.append(
                    "context window "
                    + (_fmt_tokens(context) if context is not None else "unknown")
                    + f" < required {_fmt_tokens(min_context)}"
                )

        if need_tools and not profile.supports_tools:
            reasons.append("tools required")
        if need_streaming and not profile.supports_streaming:
            reasons.append("streaming required")
        if need_structured and not profile.supports_structured:
            reasons.append("structured output required")

        if budget is not None:
            estimate = _budget_estimate(profile)
            if estimate is None:
                _flag_assumption(profile, BUDGET_ASSUMPTION)
            elif float(budget) < estimate:
                reasons.append(
                    f"budget {_fmt_usd(float(budget))} < estimated minimum {_fmt_usd(estimate)}"
                )

        if reasons:
            rejected.append(
                Rejection(model_id=profile.model_id, name=profile.name, reasons=reasons)
            )
        else:
            eligible.append(profile)

    return eligible, rejected
