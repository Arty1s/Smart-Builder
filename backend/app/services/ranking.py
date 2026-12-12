"""Evidence-based scoring and policy adjustment of eligible model profiles.

Each factor is normalized to ``0..1`` by an explicit, named function.  Factors
without evidence stay ``None`` and are excluded from the weighted mean; their
absence is charged through the uncertainty penalty.  Weights come from the
defaults, ``ROUTER_W_*`` environment overrides, and an optional explicit
``weights`` mapping, in that order of precedence.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

try:  # package import (normal application path)
    from .model_profile import ModelProfile
except ImportError:  # pragma: no cover - direct-file import in unit tests
    from model_profile import ModelProfile  # type: ignore

__all__ = ["ScoredCandidate", "rank", "default_weights", "FACTORS"]

FACTORS: tuple[str, ...] = (
    "quality",
    "task_fit",
    "cost",
    "speed",
    "reliability",
    "availability",
)

DEFAULT_WEIGHTS: dict[str, float] = {
    "quality": 0.35,
    "task_fit": 0.20,
    "cost": 0.20,
    "speed": 0.10,
    "reliability": 0.10,
    "availability": 0.05,
}

_POLICY_ALIASES: dict[str, str] = {
    "balanced": "BALANCED",
    "auto": "BALANCED",
    "automatic": "BALANCED",
    "": "BALANCED",
    "max_quality": "MAX_QUALITY",
    "quality": "MAX_QUALITY",
    "max_efficiency": "MAX_EFFICIENCY",
    "efficiency": "MAX_EFFICIENCY",
    "economy": "MAX_EFFICIENCY",
    "cost": "MAX_EFFICIENCY",
    "fastest": "FASTEST",
    "speed": "FASTEST",
}

_STATUS_AVAILABILITY: dict[str, float] = {
    "active": 1.0,
    "experimental": 0.8,
    "degraded": 0.5,
    "discovered": 0.6,
    "deprecated": 0.2,
    "disabled": 0.0,
}

_MISSING_PENALTY = 0.10
_CONFIDENCE_PENALTY = 0.05
_EFFICIENCY_QUALITY_THRESHOLD = 0.55

_DOMAIN_ALIASES: dict[str, str] = {
    "code": "coding",
    "coding": "code",
    "qa": "knowledge",
    "question_answering": "knowledge",
    "overall": "general",
    "average": "general",
}


@dataclass
class ScoredCandidate:
    model_id: int
    name: str
    score: float
    components: dict[str, float]
    expected_cost: float | None
    expected_latency_ms: float | None
    confidence: float
    assumptions: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Normalization functions (all return 0..1 or None)
# --------------------------------------------------------------------------- #


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def default_weights() -> dict[str, float]:
    """Base weights with defensive ``ROUTER_W_<FACTOR>`` overrides."""
    weights = dict(DEFAULT_WEIGHTS)
    for name in FACTORS:
        raw = os.getenv(f"ROUTER_W_{name.upper()}")
        if raw is None or not str(raw).strip():
            continue
        value = _to_float(raw)
        if value is not None and value >= 0:
            weights[name] = value
    return weights


def _resolve_weights(weights: Mapping[str, Any] | None) -> dict[str, float]:
    resolved = default_weights()
    for name, raw in (weights or {}).items():
        if name not in FACTORS:
            continue
        value = _to_float(raw)
        if value is not None and value >= 0:
            resolved[name] = value
    return resolved


def _history_for(history: Mapping[str, Any] | None, domain: str, model_id: int) -> dict[str, Any]:
    """Accept both ``{model_id: stats}`` and ``{domain: {model_id: stats}}``."""
    if not history:
        return {}
    domain_map: Any = history
    nested = history.get(domain)
    if isinstance(nested, Mapping) and not ({*FACTORS} & set(nested.keys())):
        domain_map = nested
    value = domain_map.get(model_id)
    if value is None:
        value = domain_map.get(str(model_id))
    return dict(value) if isinstance(value, Mapping) else {}


def _domain_keys(domain: str) -> tuple[str, ...]:
    canonical = str(domain).strip().lower()
    keys = [canonical, canonical.replace("-", "_")]
    alias = _DOMAIN_ALIASES.get(canonical)
    if alias and alias not in keys:
        keys.append(alias)
    return tuple(keys)


def _mean(values: Iterable[float]) -> float | None:
    collected = list(values)
    return sum(collected) / len(collected) if collected else None


def quality_unit(profile: ModelProfile) -> float | None:
    """Overall quality: an explicit benchmark key, else the benchmark mean."""
    for key in ("quality", "overall", "general"):
        value = _to_float(profile.benchmark.get(key))
        if value is not None:
            return _clamp01(value)
    mean = _mean(_to_float(value) for value in profile.benchmark.values())
    return _clamp01(mean) if mean is not None else None


def task_fit_unit(profile: ModelProfile, task_domain: str) -> float | None:
    """Task fit: the domain benchmark, else the benchmark mean, else None."""
    for key in _domain_keys(task_domain):
        value = _to_float(profile.benchmark.get(key))
        if value is not None:
            return _clamp01(value)
        capital = _to_float(profile.benchmark.get(key.capitalize()))
        if capital is not None:
            return _clamp01(capital)
    mean = _mean(_to_float(value) for value in profile.benchmark.values())
    return _clamp01(mean) if mean is not None else None


def retry_factor(history: Mapping[str, Any]) -> tuple[float, list[str]]:
    """Expected calls to offset a measured failure probability (capped at 3)."""
    probability = _to_float(history.get("decayed_success"))
    if probability is None:
        probability = _to_float(history.get("success_rate"))
    if probability is None:
        return 1.0, ["no success history: retry factor assumed 1.0"]
    return min(3.0, 1.0 / max(probability, 0.35)), []


def expected_cost(
    profile: ModelProfile,
    *,
    input_tokens: int,
    output_tokens: int,
    retry: float,
) -> tuple[float | None, list[str]]:
    """Observed price x assumed tokens x retry factor; None when price is unknown."""
    in_cost = _to_float(profile.input_cost)
    out_cost = _to_float(profile.output_cost)
    if in_cost is None or out_cost is None:
        return None, ["pricing incomplete: cost component excluded"]
    value = (input_tokens / 1_000_000 * in_cost + output_tokens / 1_000_000 * out_cost) * retry
    return max(0.0, value), []


def cost_unit(
    cost: float | None, known_costs: Sequence[float], budget: float | None
) -> float | None:
    """Budget-relative when a budget exists, otherwise relative to the field."""
    if cost is None:
        return None
    if budget is not None and budget > 0:
        return _clamp01(1.0 - min(cost / float(budget), 1.0))
    if not known_costs:
        return None
    cheapest = min(known_costs)
    if cheapest <= 0:
        return 1.0 if cost <= 0 else 0.0
    return _clamp01(cheapest / cost)


def speed_unit(latency_ms: float | None, known: Sequence[float]) -> float | None:
    """Relative inverse of p95 latency -- the fastest observed model scores 1."""
    if latency_ms is None or not known:
        return None
    fastest = max(min(known), 1.0)
    return _clamp01(fastest / max(latency_ms, 1.0))


def reliability_unit(history: Mapping[str, Any]) -> tuple[float | None, list[str]]:
    """Decayed success rate is the reliability signal."""
    value = _to_float(history.get("decayed_success"))
    if value is not None:
        return _clamp01(value), []
    fallback = _to_float(history.get("success_rate"))
    if fallback is not None:
        return _clamp01(fallback), ["decayed success unavailable: used success_rate"]
    return None, []


def availability_unit(profile: ModelProfile) -> float:
    """Health + enabled flags discounted by lifecycle status."""
    status_factor = _STATUS_AVAILABILITY.get(str(profile.status).lower(), 0.5)
    enabled_factor = 1.0 if profile.enabled else 0.0
    healthy_factor = 1.0 if profile.healthy else 0.0
    return _clamp01(status_factor * (0.4 * enabled_factor + 0.6 * healthy_factor))


def confidence_value(history: Mapping[str, Any]) -> float:
    """Caller confidence when supplied, else min(1, n / 30)."""
    supplied = _to_float(history.get("confidence"))
    if supplied is not None:
        return _clamp01(supplied)
    n_samples = _to_float(history.get("n"))
    if n_samples is None:
        return 0.0
    return _clamp01(min(1.0, max(0.0, n_samples) / 30.0))


def latency_value(history: Mapping[str, Any]) -> float | None:
    for key in ("p95_latency_ms", "p95", "avg_latency_ms"):
        value = _to_float(history.get(key))
        if value is not None:
            return value
    return None


def uncertainty_penalty(missing_ratio: float, confidence: float) -> float:
    return -_MISSING_PENALTY * missing_ratio - _CONFIDENCE_PENALTY * (1.0 - confidence)


def _policy_adjustments(policy: str, weights: dict[str, float]) -> tuple[dict[str, float], str]:
    canonical = _POLICY_ALIASES.get(str(policy).strip().lower(), "BALANCED")
    adjusted = dict(weights)
    if canonical == "MAX_QUALITY":
        adjusted["quality"] *= 2.0
        adjusted["task_fit"] *= 2.0
    elif canonical == "MAX_EFFICIENCY":
        adjusted["cost"] *= 2.0
    elif canonical == "FASTEST":
        adjusted["speed"] *= 3.0
    return adjusted, canonical


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def rank(
    profiles: Iterable[ModelProfile],
    *,
    task_domain: str,
    policy: str,
    budget: float | None = None,
    weights: dict | None = None,
    history: dict | None = None,
    input_tokens: int = 2000,
    expected_output_tokens: int = 800,
) -> list[ScoredCandidate]:
    """Score and order candidates; ties break deterministically on ``model_id``."""
    candidates = list(profiles)
    effective_weights, canonical_policy = _policy_adjustments(
        policy, _resolve_weights(weights)
    )

    per_model: list[dict[str, Any]] = []
    for profile in candidates:
        observed = _history_for(history, task_domain, profile.model_id)
        assumptions: list[str] = []

        retry, notes = retry_factor(observed)
        assumptions.extend(notes)
        cost, notes = expected_cost(
            profile,
            input_tokens=input_tokens,
            output_tokens=expected_output_tokens,
            retry=retry,
        )
        assumptions.extend(notes)
        fit = task_fit_unit(profile, task_domain)
        if fit is None:
            assumptions.append("no benchmark evidence: task_fit excluded")
        quality = quality_unit(profile)
        reliability, notes = reliability_unit(observed)
        assumptions.extend(notes)

        per_model.append(
            {
                "profile": profile,
                "history": observed,
                "assumptions": assumptions,
                "cost": cost,
                "latency": latency_value(observed),
                "units": {
                    "quality": quality,
                    "task_fit": fit,
                    "cost": None,
                    "speed": None,
                    "reliability": reliability,
                    "availability": availability_unit(profile),
                },
                "confidence": confidence_value(observed),
            }
        )

    known_costs = [item["cost"] for item in per_model if item["cost"] is not None]
    known_latencies = [item["latency"] for item in per_model if item["latency"] is not None]
    for item in per_model:
        units = item["units"]
        units["cost"] = cost_unit(item["cost"], known_costs, budget)
        units["speed"] = speed_unit(item["latency"], known_latencies)
        if units["speed"] is None:
            item["assumptions"].append("no p95 latency history: speed component excluded")

        missing = sum(1 for name in FACTORS if units[name] is None)
        missing_ratio = missing / len(FACTORS)
        penalty = uncertainty_penalty(missing_ratio, item["confidence"])

        weighted = 0.0
        denominator = 0.0
        for name in FACTORS:
            unit = units[name]
            if unit is None:
                continue
            weight = float(effective_weights[name])
            weighted += weight * unit
            denominator += weight
        base = weighted / denominator if denominator > 0 else 0.0
        item["score"] = _clamp01(base + penalty)
        item["missing_ratio"] = missing_ratio
        item["penalty"] = penalty
        item["base"] = base

    scored = [
        ScoredCandidate(
            model_id=item["profile"].model_id,
            name=item["profile"].name,
            score=item["score"],
            components={
                **{name: item["units"][name] for name in FACTORS},
                "weights": dict(effective_weights),
                **{f"weight_{name}": float(effective_weights[name]) for name in FACTORS},
                "missing_component_ratio": item["missing_ratio"],
                "uncertainty_penalty": item["penalty"],
                "penalty": item["penalty"],
                "base_score": item["base"],
            },
            expected_cost=item["cost"],
            expected_latency_ms=item["latency"],
            confidence=item["confidence"],
            assumptions=list(item["assumptions"]),
        )
        for item in per_model
    ]
    scored.sort(key=lambda candidate: (-candidate.score, candidate.model_id))

    if canonical_policy == "MAX_EFFICIENCY":
        qualified = [
            candidate
            for candidate in scored
            if (candidate.components.get("quality") or 0.0) >= _EFFICIENCY_QUALITY_THRESHOLD
        ]
        if not qualified and scored:
            best = scored[0]
            best.assumptions.append(
                "quality threshold 0.55 excluded all candidates: kept highest-scoring model"
            )
            qualified = [best]
        for candidate in qualified:
            candidate.assumptions.append(
                f"MAX_EFFICIENCY quality threshold {_EFFICIENCY_QUALITY_THRESHOLD} applied"
            )
        return qualified

    return scored
