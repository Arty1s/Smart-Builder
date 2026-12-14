"""Evidence-based scoring and policy adjustment of eligible model profiles.

Each factor is normalized to ``0..1`` by an explicit, named function.  Factors
without evidence stay ``None`` and are excluded from the weighted mean; their
absence is charged through the uncertainty penalty.  Weights come from the
defaults, ``ROUTER_W_*`` environment overrides, and an optional explicit
``weights`` mapping, in that order of precedence.

Calibration (Phase 2, P0.7)
---------------------------
* After any policy adjustment the weights used for scoring are renormalized to
  sum to 1.  The historical raw weights remain exposed as ``weights`` and
  ``weight_<factor>`` for backward compatibility; the calibrated values are
  ``normalized_weights`` / ``normalized_weight_<factor>``.  Because scoring
  divides by the weight sum, this is score-preserving.
* ``task_fit`` and ``quality`` can be computed from the *same* benchmark.  When
  they are numerically equal (to 1e-9) the fit weight is halved and the flag
  ``dedupe_adjusted`` is set, removing the double count.
* The uncertainty penalty is capped at 0.12 in magnitude and decays as
  ``1 / (1 + n / 10)`` with the number of observations, so a new model is not
  permanently excluded for lack of history.  The legacy
  :func:`uncertainty_penalty` helper is unchanged;
  :func:`calibrated_uncertainty_penalty` is used for scoring.
* ``MAX_EFFICIENCY`` applies its quality threshold (env
  ``MAX_EFFICIENCY_QUALITY_THRESHOLD``, default ``0.55``) after normalization.
  ``FASTEST`` prefers ``expected_end_to_end_latency_s`` from history when
  available and falls back to ``latency_ms``.
* ``AUTO`` adapts weights only when a task profile/complexity/validation is
  supplied: complexity >= 4 or "complex" -> quality x1.30, reliability x1.20;
  complexity <= 2 or "simple" -> cost x1.30, speed x1.20; validation strict /
  verified -> quality x1.25, reliability x1.25; validation lenient / draft ->
  cost x1.20.  Without that evidence ``AUTO`` is identical to ``BALANCED``.

``confidence`` is a heuristic calibration signal, never a correctness
probability.  Every scored candidate carries ``confidence_kind="heuristic"``
and a ``calibration_note`` saying so.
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

__all__ = [
    "ScoredCandidate",
    "rank",
    "default_weights",
    "FACTORS",
    "calibrated_uncertainty_penalty",
    "efficiency_quality_threshold",
    "normalize_weights",
]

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
    # MANUAL shares BALANCED weights on purpose: ranking orders candidates
    # but the router binds execution to the user-selected model only
    # (enforced in router path). Rank scores remain comparable.
    "manual": "BALANCED",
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
_UNCERTAINTY_CAP = 0.12
_UNCERTAINTY_DECAY_SCALE = 10.0
_CONFIDENCE_KIND = "heuristic"
_END_TO_END_LATENCY_KEYS = ("expected_end_to_end_latency_s", "end_to_end_latency_s")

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
    #: Heuristic calibration signal -- explicitly NOT a correctness probability.
    confidence_kind: str = _CONFIDENCE_KIND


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


def _profile_load(profile: ModelProfile) -> tuple[float | None, Mapping[str, Any] | None]:
    """Real-time load snapshot attached by ``system_load.enrich_profiles``.

    Returns ``(load_score, snapshot)``; both are ``None`` when no load
    evidence was attached, in which case scoring is exactly the legacy path.
    """
    extra = getattr(profile, "extra", None)
    if not isinstance(extra, Mapping):
        return None, None
    snap = extra.get("system_load")
    if not isinstance(snap, Mapping):
        return None, None
    raw = snap.get("load_score")
    score = _to_float(raw)
    if score is None:
        return None, snap
    return _clamp01(score), snap


def load_latency_inflation(load_score: float | None) -> float:
    """Queueing latency multiplier: 1x idle .. 3x saturated (see system_load)."""
    if load_score is None:
        return 1.0
    return 1.0 + 2.0 * (1.0 - _clamp01(load_score))


def availability_unit(profile: ModelProfile) -> float:
    """Health + enabled flags discounted by lifecycle status and live load."""
    status_factor = _STATUS_AVAILABILITY.get(str(profile.status).lower(), 0.5)
    enabled_factor = 1.0 if profile.enabled else 0.0
    healthy_factor = 1.0 if profile.healthy else 0.0
    base = status_factor * (0.4 * enabled_factor + 0.6 * healthy_factor)
    load_score, _snap = _profile_load(profile)
    if load_score is not None:
        # A saturated model is available in name only; discount it, but never
        # to zero here -- hard exclusion lives in eligibility, and MANUAL
        # selection must remain possible.
        base *= 0.3 + 0.7 * load_score
    return _clamp01(base)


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


def end_to_end_latency_ms(history: Mapping[str, Any]) -> float | None:
    """FASTEST signal: full expected latency in seconds, converted to ms."""
    for key in _END_TO_END_LATENCY_KEYS:
        value = _to_float(history.get(key))
        if value is not None:
            return max(0.0, value) * 1000.0
    return None


def uncertainty_penalty(missing_ratio: float, confidence: float) -> float:
    """Legacy un-capped penalty (kept for direct callers and tests)."""
    return -_MISSING_PENALTY * missing_ratio - _CONFIDENCE_PENALTY * (1.0 - confidence)


def observed_n(history: Mapping[str, Any]) -> float:
    """Number of observations backing a history record (0 when unknown)."""
    return _to_float(history.get("n")) or 0.0


def calibrated_uncertainty_penalty(
    missing_ratio: float, confidence: float, n_samples: Any = 0
) -> float:
    """Magnitude-capped, sample-count-decayed version used for scoring.

    ``min(raw, 0.12)`` in magnitude, then ``* 1 / (1 + n / 10)``.  A model with
    no history is penalized; after 10 observations the penalty is halved, after
    40 it is a fifth, so new models are not permanently excluded.
    """
    raw = uncertainty_penalty(missing_ratio, confidence)
    capped = max(raw, -_UNCERTAINTY_CAP)
    samples = _to_float(n_samples)
    decay = 1.0 / (1.0 + max(0.0, samples or 0.0) / _UNCERTAINTY_DECAY_SCALE)
    return capped * decay


def efficiency_quality_threshold() -> float:
    """Quality floor for MAX_EFFICIENCY (env override, default 0.55)."""
    raw = os.getenv("MAX_EFFICIENCY_QUALITY_THRESHOLD")
    value = _to_float(raw) if raw is not None else None
    if value is None or value < 0.0 or value > 1.0:
        return _EFFICIENCY_QUALITY_THRESHOLD
    return value


def normalize_weights(weights: Mapping[str, Any]) -> dict[str, float]:
    """Renormalize non-negative weights so they sum to 1."""
    cleaned = {name: max(0.0, _to_float(weights.get(name)) or 0.0) for name in FACTORS}
    total = sum(cleaned.values())
    if total <= 0:
        equal = 1.0 / len(FACTORS)
        return {name: equal for name in FACTORS}
    return {name: cleaned[name] / total for name in FACTORS}


def _dedupe_weights(
    units: Mapping[str, Any], weights: Mapping[str, float]
) -> tuple[dict[str, float], bool]:
    """Halve ``task_fit`` when it is a restatement of ``quality``."""
    quality = units.get("quality")
    fit = units.get("task_fit")
    adjusted = dict(weights)
    if (
        quality is not None
        and fit is not None
        and math.isclose(float(quality), float(fit), rel_tol=0.0, abs_tol=1e-9)
    ):
        adjusted["task_fit"] = float(adjusted.get("task_fit", 0.0)) * 0.5
        return adjusted, True
    return adjusted, False


def _profile_value(source: Any, names: Sequence[str]) -> Any:
    if source is None:
        return None
    if isinstance(source, Mapping):
        for name in names:
            if name in source:
                return source[name]
        return None
    for name in names:
        if hasattr(source, name):
            return getattr(source, name)
    return None


def _auto_adapt_weights(
    weights: Mapping[str, float], task_profile: Any
) -> tuple[dict[str, float], list[str]]:
    """Documented complexity/validation -> weight mapping for AUTO policy."""
    adjusted = dict(weights)
    notes: list[str] = []
    if not task_profile:
        return adjusted, notes

    complexity = _profile_value(task_profile, ("complexity", "estimated_complexity"))
    validation = _profile_value(task_profile, ("validation", "validation_mode", "strictness"))
    complexity_text = str(complexity).strip().lower() if complexity is not None else ""
    complexity_number = _to_float(complexity)

    if (complexity_number is not None and complexity_number >= 4.0) or complexity_text in (
        "complex",
        "hard",
        "high",
    ):
        adjusted["quality"] *= 1.30
        adjusted["reliability"] *= 1.20
        notes.append("AUTO: complex task -> quality x1.30, reliability x1.20")
    elif (complexity_number is not None and complexity_number <= 2.0) or complexity_text in (
        "simple",
        "easy",
        "low",
    ):
        adjusted["cost"] *= 1.30
        adjusted["speed"] *= 1.20
        notes.append("AUTO: simple task -> cost x1.30, speed x1.20")

    validation_text = str(validation).strip().lower() if validation is not None else ""
    if validation_text in ("strict", "verified", "high", "required"):
        adjusted["quality"] *= 1.25
        adjusted["reliability"] *= 1.25
        notes.append("AUTO: strict validation -> quality x1.25, reliability x1.25")
    elif validation_text in ("lenient", "draft", "low", "none"):
        adjusted["cost"] *= 1.20
        notes.append("AUTO: lenient validation -> cost x1.20")
    return adjusted, notes


def _calibration_note(item: Mapping[str, Any], auto_notes: Sequence[str]) -> str:
    """Auditable note attached to every scored candidate."""
    parts = ["weights renormalized to sum=1 for scoring"]
    if item.get("dedupe_adjusted"):
        parts.append("task_fit/quality double count removed: fit weight halved")
    parts.extend(auto_notes)
    parts.append("uncertainty penalty magnitude <=0.12 and decays with n")
    parts.append(
        'confidence_kind="heuristic": confidence is a heuristic signal, '
        "not a calibrated correctness measure"
    )
    return "; ".join(parts)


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
    task_profile: Any = None,
    complexity: Any = None,
    validation: Any = None,
    quality_history: dict | None = None,
    user_affinity: dict | None = None,
    manual_model_id: Any = None,
) -> list[ScoredCandidate]:
    from .canonical_routing import (
        canonical_eligibility,
        canonical_scoring,
        normalize_from_profile,
        EligibilityRequirements,
    )

    candidates = list(profiles)
    evidences = []
    for profile in candidates:
        observed = _history_for(history, task_domain, profile.model_id)
        load_snap = None
        extra = getattr(profile, "extra", None)
        if isinstance(extra, Mapping):
            load_snap = extra.get("system_load")
        ev = normalize_from_profile(profile, observed, load_snap, task_domain=task_domain)
        ev._profile = profile
        evidences.append(ev)

    elig_evs, _ = canonical_eligibility(
        evidences,
        # Parity with dispatch: a present budget makes unknown pricing
        # ineligible (same canonical rule both entry points).
        EligibilityRequirements(budget=budget, hard_budget=budget is not None, reason_style="profile"),
    )
    eligible_ids = {id(ev) for ev in elig_evs}
    for ev in evidences:
        ev.eligible = id(ev) in eligible_ids
    canonical_policy = _POLICY_ALIASES.get(str(policy).strip().lower(), 'BALANCED')
    if canonical_policy in ('BALANCED', 'AUTOMATIC'):
        for ev in evidences:
            if ev.quality is not None and ev.quality < 0.60:
                ev.eligible = False

    scored_evs = canonical_scoring(
        evidences,
        policy=policy,
        budget=budget,
        weights_override=weights,
        input_tokens=input_tokens,
        output_tokens=expected_output_tokens,
        task_profile=task_profile,
        complexity=complexity,
        validation=validation,
        quality_history=quality_history,
        user_affinity=user_affinity,
    )

    id2elig = {id(ev): (id(ev) in eligible_ids) for ev in evidences}
    for ev in evidences:
        if ev.quality is not None and ev.quality < 0.60:
            id2elig[id(ev)] = False

    eligible_evs_list = [ev for ev in evidences if id2elig.get(id(ev), False)]
    ineligible_evs_list = [ev for ev in evidences if not id2elig.get(id(ev), False)]

    scored_eligible = canonical_scoring(
        eligible_evs_list,
        policy=policy,
        budget=budget,
        weights_override=weights,
        input_tokens=input_tokens,
        output_tokens=expected_output_tokens,
        task_profile=task_profile,
        complexity=complexity,
        validation=validation,
        quality_history=quality_history,
        user_affinity=user_affinity,
    )
    scored_ineligible = canonical_scoring(
        ineligible_evs_list,
        policy=policy,
        budget=budget,
        weights_override=weights,
        input_tokens=input_tokens,
        output_tokens=expected_output_tokens,
        task_profile=task_profile,
        complexity=complexity,
        validation=validation,
        quality_history=quality_history,
        user_affinity=user_affinity,
    )
    for ev in scored_eligible:
        ev.eligible = True
    for ev in scored_ineligible:
        ev.eligible = False
    scored_evs = scored_eligible + scored_ineligible

    eligible_scored = [ev for ev in scored_evs if getattr(ev, "eligible", True)]
    ineligible_scored = [ev for ev in scored_evs if not getattr(ev, "eligible", True)]
    returned_ids = {id(ev) for ev in scored_evs}
    for ev in evidences:
        if id(ev) not in returned_ids and not getattr(ev, "eligible", True):
            ineligible_scored.append(ev)
    final_evs = eligible_scored + ineligible_scored

    out = []
    for ev in final_evs:
        profile = getattr(ev, "_profile", None)
        components = dict(ev.components or {})
        if "weights" not in components:
            components["weights"] = {}
        out.append(
            ScoredCandidate(
                model_id=profile.model_id if profile is not None else (ev.model_id_int or 0),
                name=profile.name if profile is not None else ev.name,
                score=float(ev.score or 0.0),
                components=components,
                expected_cost=ev.expected_cost,
                expected_latency_ms=ev.expected_latency_ms,
                confidence=float(ev.confidence or 0.0),
                assumptions=list(ev.assumptions or []),
                confidence_kind="heuristic",
            )
        )
    # RU-08: MANUAL with an explicit target honours the user's pick exactly
    # like dispatch (chosen first, never substituted).  Without a target,
    # MANUAL keeps its documented BALANCED-alias ordering (characterized).
    if str(policy).strip().lower() == "manual" and manual_model_id is not None:
        _idx = next(
            (
                i for i, c in enumerate(out)
                if str(c.model_id) == str(manual_model_id) or c.name == str(manual_model_id)
            ),
            None,
        )
        if _idx is None:
            raise ValueError(f"MANUAL model {manual_model_id!r} not among candidates")
        _chosen = out.pop(_idx)
        _chosen.assumptions.append(f"MANUAL: user-selected model {manual_model_id!r} honoured (no substitution)")
        _chosen.components["manual_pick"] = True
        out.insert(0, _chosen)
    return out
