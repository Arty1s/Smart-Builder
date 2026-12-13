"""Capability / policy eligibility filtering for router candidates.

Delegates to canonical_routing for the actual rules; preserves the public
``Rejection`` dataclass and reason strings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

try:
    from .canonical_routing import (
        EligibilityRequirements,
        canonical_eligibility,
        normalize_from_profile,
    )
    from .model_profile import ModelProfile
except ImportError:  # pragma: no cover
    from canonical_routing import (  # type: ignore
        EligibilityRequirements,
        canonical_eligibility,
        normalize_from_profile,
    )
    from model_profile import ModelProfile  # type: ignore

__all__ = ["Rejection", "filter_eligible", "UNKNOWN_PRICING_HARD_BUDGET"]

ASSUMED_INPUT_TOKENS = 2000
ASSUMED_OUTPUT_TOKENS = 800
BUDGET_ASSUMPTION = "budget check skipped: pricing unknown"
UNKNOWN_PRICING_HARD_BUDGET = "unknown pricing with hard budget"


@dataclass
class Rejection:
    model_id: int
    name: str
    reasons: list[str] = field(default_factory=list)


def _load_snap(profile):
    extra = getattr(profile, "extra", None)
    if isinstance(extra, dict):
        return extra.get("system_load")
    return None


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
    hard_budget: bool = False,
) -> tuple[list[ModelProfile], list[Rejection]]:
    profiles = list(profiles)
    evidences = []
    for profile in profiles:
        load_snap = _load_snap(profile)
        ev = normalize_from_profile(profile, None, load_snap)
        ev._profile = profile
        evidences.append(ev)

    req = EligibilityRequirements(
        required_capabilities=tuple(required_capabilities),
        required_modalities=tuple(required_modalities),
        min_context=min_context,
        need_tools=need_tools,
        need_streaming=need_streaming,
        need_structured=need_structured,
        budget=budget,
        hard_budget=hard_budget,
        allowed_model_ids=set(allowed_model_ids) if allowed_model_ids is not None else None,
        allowed_providers=set(allowed_providers) if allowed_providers is not None else None,
        allow_statuses=tuple(allow_statuses),
        reason_style="profile",
        needed_tokens=ASSUMED_INPUT_TOKENS,
        output_tokens=ASSUMED_OUTPUT_TOKENS,
    )
    eligible_evs, rejected_evs = canonical_eligibility(evidences, req)

    eligible_ids = {id(ev) for ev in eligible_evs}
    eligible_profiles = [p for p, ev in zip(profiles, evidences) if id(ev) in eligible_ids]

    if not hard_budget and budget is not None:
        for profile, ev in zip(profiles, evidences):
            if ev.pricing_known:
                continue
            if id(ev) in eligible_ids:
                assumptions = profile.extra.setdefault("assumptions", [])
                if isinstance(assumptions, list) and BUDGET_ASSUMPTION not in assumptions:
                    assumptions.append(BUDGET_ASSUMPTION)

    rejected_list: list[Rejection] = []
    rej_map = {}
    for r in rejected_evs:
        rej_map[str(r.model_id)] = r
    for ev in evidences:
        if id(ev) in eligible_ids:
            continue
        mid = ev.model_id_int if ev.model_id_int is not None else ev.model_id
        rej = rej_map.get(str(mid)) or rej_map.get(str(ev.model_id))
        reasons = list(rej.reasons) if rej else []
        profile = ev._profile
        rejected_list.append(Rejection(model_id=profile.model_id, name=profile.name, reasons=reasons))

    return eligible_profiles, rejected_list
