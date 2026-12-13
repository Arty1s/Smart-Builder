"""Decision receipts for Router v3 (Team A).

A receipt is the auditable record of one routing decision: what was asked,
which policy applied, which strategy was chosen, which models were picked or
rejected (with per-model reasons), and what it is expected to cost.  Receipts
contain no prompts, no secrets and no chain-of-thought — only the decision and
its auditable inputs.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

ROUTER_VERSION = "3.0"


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value
    enum_value = getattr(value, "value", None)
    if isinstance(enum_value, str):
        return enum_value
    return str(value)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _candidate_field(candidate: Any, keys: tuple[str, ...], default: Any = None) -> Any:
    if isinstance(candidate, Mapping):
        for key in keys:
            if key in candidate and candidate[key] is not None:
                return candidate[key]
        return default
    for key in keys:
        value = getattr(candidate, key, None)
        if value is not None:
            return value
    return default


def _to_float(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def _profile_value(profile: Any, key: str, default: Any = None) -> Any:
    if profile is None:
        return default
    if isinstance(profile, Mapping):
        return profile.get(key, default)
    value = getattr(profile, key, default)
    if callable(value):
        return default
    return value


class SelectedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str
    name: str
    role: str = "primary"


class CandidateEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str
    score: float
    components: dict[str, Any] = Field(default_factory=dict)
    expected_cost: float | None = None


class RejectedEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str
    reasons: list[str] = Field(default_factory=list)


class DecisionReceipt(BaseModel):
    """Auditable record of a single routing decision (no secrets, no CoT)."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    task_type: str = "general"
    complexity: int = Field(ge=1, le=5, default=3)
    capabilities: list[str] = Field(default_factory=list)
    policy: str = "BALANCED"
    strategy: str = "SINGLE"
    selected: list[SelectedModel] = Field(default_factory=list)
    candidates: list[CandidateEntry] = Field(default_factory=list)
    rejected: list[RejectedEntry] = Field(default_factory=list)
    est_cost: float = Field(ge=0.0, default=0.0)
    est_latency_s: float = Field(ge=0.0, default=0.0)
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    tradeoffs: str = ""
    router_version: str = ROUTER_VERSION
    benchmark_snapshot: dict[str, float | None] = Field(default_factory=dict)
    created_at: str = Field(default_factory=_utcnow_iso)

    @field_validator("strategy", mode="before")
    @classmethod
    def _normalize_strategy(cls, v: Any) -> str:
        return _text(v, "SINGLE").strip().upper() or "SINGLE"


def _normalize_rejected(rejected: Any) -> list[RejectedEntry]:
    entries: list[RejectedEntry] = []
    for item in _as_list(rejected):
        if isinstance(item, RejectedEntry):
            entries.append(item)
            continue
        if isinstance(item, Mapping):
            model_id = _text(item.get("model_id", item.get("id", "unknown")), "unknown")
            reasons: list[str] = []
            raw_reasons = item.get("reasons", item.get("reason", []))
            for reason in _as_list(raw_reasons):
                text = str(reason).strip()
                if text:
                    reasons.append(text)
            entries.append(RejectedEntry(model_id=model_id, reasons=reasons or ["rejected"]))
            continue
        model_id = _text(getattr(item, "model_id", item), "unknown")
        raw = getattr(item, "reasons", getattr(item, "reason", []))
        reasons = [str(r).strip() for r in _as_list(raw) if str(r).strip()]
        entries.append(RejectedEntry(model_id=model_id, reasons=reasons or ["rejected"]))
    return entries


def _normalize_candidates(scored: Any) -> list[CandidateEntry]:
    entries: list[CandidateEntry] = []
    for item in _as_list(scored):
        if isinstance(item, CandidateEntry):
            entries.append(item)
            continue
        model_id = _text(
            _candidate_field(item, ("model_id", "id", "name"), "unknown"), "unknown"
        )
        score = _to_float(_candidate_field(item, ("score", "total", "quality"), 0.0), 0.0)
        components: dict[str, Any] = {}
        raw_components = _candidate_field(item, ("components", "parts", "breakdown"), None)
        if isinstance(raw_components, Mapping):
            components = {str(k): v for k, v in raw_components.items()}
        else:
            for key in ("bench_score", "bench", "reliability", "observed_score", "total"):
                value = _candidate_field(item, (key,), None)
                if value is not None:
                    components[key] = _to_float(value, 0.0)
            # RU-20: assumption labelling must survive into the receipt —
            # assumed bench/reliability numbers are never presented bare.
            for key in ("is_assumption", "pricing_known"):
                value = _candidate_field(item, (key,), None)
                if value is not None:
                    components[key] = value
            _hs = _candidate_field(item, ("history_status",), None)
            if _hs:
                components["history_status"] = str(_hs)
                if "unmeasured" in str(_hs) or "insufficient" in str(_hs) or "assumed" in str(_hs):
                    components.setdefault("is_assumption", True)
            _assumps = _candidate_field(item, ("assumptions",), None)
            if _assumps:
                components["assumptions"] = [str(a) for a in _as_list(_assumps)]
        cost = _candidate_field(
            item, ("expected_cost", "cost_estimate", "cost", "cost_usd_used", "cost_usd"), None
        )
        entries.append(
            CandidateEntry(
                model_id=model_id,
                score=round(score, 6),
                components=components,
                expected_cost=None if cost is None else max(0.0, _to_float(cost, 0.0)),
            )
        )
    return entries


def build_receipt(
    profile: Any,
    policy: Any,
    strategy_choice: Any,
    scored_candidates: Any,
    rejected: Any,
    router_version: str = ROUTER_VERSION,
    benchmark_snapshot: Mapping[str, float | None] | None = None,
) -> dict[str, Any]:
    """Build a receipt dict from routing inputs (all inputs duck-typed).

    ``scored_candidates`` must be in rank order (best first); the head of the
    list is recorded as the selected model.
    """
    task_type = _text(
        _profile_value(profile, "primary_domain", None)
        or _profile_value(profile, "task_category", None)
        or _profile_value(profile, "task_type", None)
        or "general",
        "general",
    ).lower()
    complexity = int(_to_float(_profile_value(profile, "complexity", 3), 3))
    complexity = max(1, min(5, complexity))
    capabilities = [
        str(c) for c in _as_list(_profile_value(profile, "required_capabilities", [])) if str(c).strip()
    ]
    needs_validation = _profile_value(profile, "needs_validation", None)
    if needs_validation is None:
        needs_validation = _profile_value(profile, "needs_research", False)

    strategy_mode = _text(
        _candidate_field(strategy_choice, ("mode", "strategy"), "SINGLE"), "SINGLE"
    ).upper()
    expected_cost = _to_float(_candidate_field(strategy_choice, ("expected_cost", "est_cost"), 0.0), 0.0)
    expected_latency = _to_float(
        _candidate_field(strategy_choice, ("expected_latency_s", "est_latency_s", "latency"), 0.0), 0.0
    )

    candidate_entries = _normalize_candidates(scored_candidates)
    rejected_entries = _normalize_rejected(rejected)

    if candidate_entries:
        head = candidate_entries[0]
        head_cost = head.expected_cost if head.expected_cost is not None else expected_cost
        selected = [SelectedModel(model_id=head.model_id, name=head.model_id, role="primary")]
        est_cost = max(0.0, head_cost)
        bench = _to_float(head.components.get("bench_score", head.components.get("bench")), 0.5)
        reliability = _to_float(head.components.get("reliability", 0.9), 0.9)
        confidence = round(max(0.05, min(0.95, bench * 0.7 + reliability * 0.3)), 3)
        est_latency = expected_latency
    else:
        selected = []
        est_cost = max(0.0, expected_cost)
        confidence = 0.05
        est_latency = max(0.0, expected_latency)

    snapshot: dict[str, float | None] = {}
    if isinstance(benchmark_snapshot, Mapping):
        for key, value in benchmark_snapshot.items():
            snapshot[str(key)] = None if value is None else _to_float(value, 0.0)

    tradeoff_bits = [
        f"strategy {strategy_mode} at an estimated ${est_cost:.6f} and {est_latency:.3f}s latency"
    ]
    if len(candidate_entries) > 1:
        tradeoff_bits.append(
            f"{len(candidate_entries) - 1} lower-ranked alternative(s) not selected"
        )
    if rejected_entries:
        tradeoff_bits.append(f"{len(rejected_entries)} candidate(s) rejected on hard filters")
    if _to_float(str(_profile_value(profile, "budget_sensitivity", "low") == "high"), 0.0):
        tradeoff_bits.append("budget-sensitive request favours cheaper execution")
    tradeoffs = (
        f"Selected {selected[0].model_id!r} for {task_type} "
        f"(complexity {complexity}/5) under {str(_text(policy, 'BALANCED')).upper()} policy: "
        + "; ".join(tradeoff_bits)
        + "."
    )

    receipt = DecisionReceipt(
        task_type=task_type,
        complexity=complexity,
        capabilities=capabilities,
        policy=_text(policy, "BALANCED").strip().upper() or "BALANCED",
        strategy=strategy_mode,
        selected=selected,
        candidates=candidate_entries,
        rejected=rejected_entries,
        est_cost=round(est_cost, 6),
        est_latency_s=round(est_latency, 6),
        confidence=confidence,
        tradeoffs=tradeoffs,
        router_version=str(router_version or ROUTER_VERSION),
        benchmark_snapshot=snapshot,
    )
    return receipt.model_dump(mode="json")


def human_explanation(receipt: Mapping[str, Any] | DecisionReceipt) -> str:
    """One-to-two-sentence, secret-free summary of a receipt."""
    data = receipt.model_dump(mode="json") if isinstance(receipt, DecisionReceipt) else dict(receipt or {})
    selected = data.get("selected") or []
    name = "no model"
    if selected and isinstance(selected[0], Mapping):
        name = str(selected[0].get("model_id") or selected[0].get("name") or "no model")
    task_type = str(data.get("task_type") or "general")
    complexity = data.get("complexity", 3)
    policy = str(data.get("policy") or "BALANCED")
    strategy = str(data.get("strategy") or "SINGLE")
    est_cost = _to_float(data.get("est_cost"), 0.0)
    est_latency = _to_float(data.get("est_latency_s"), 0.0)
    first = (
        f"Selected {name!r} for {task_type} (complexity {complexity}/5) "
        f"under {policy} policy using {strategy} execution "
        f"(est. ${est_cost:.6f}, ~{est_latency:.3f}s)."
    )
    rejected = data.get("rejected") or []
    if rejected:
        first += f" {len(rejected)} alternative(s) were rejected on eligibility filters."
    return first


__all__ = [
    "ROUTER_VERSION",
    "SelectedModel",
    "CandidateEntry",
    "RejectedEntry",
    "DecisionReceipt",
    "build_receipt",
    "human_explanation",
]
