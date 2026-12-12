"""Execution-strategy selection for Router v3 (Team A).

Chooses between SINGLE, SAME_MODEL_MULTI and MULTI_MODEL_MULTI execution by
comparing *utilities* built from measurable inputs only:

* ``expected_quality`` — best candidate score ``q`` plus a validation bonus:
  same-model gains ``+0.08`` when the task needs validation, multi-model gains
  ``+0.12`` when the task needs validation **and** spans >= 2 domains.
* ``expected_cost`` — cost of the best candidate scaled by ``1x / 2.2x / 3.2x``.
* ``expected_latency`` — latency of the best candidate scaled by ``1x / 2.4x / 3.5x``.
* ``risk penalty`` — high-risk tasks are penalised for fan-out execution.

Utility model (all terms documented and configurable via ``weights``)::

    U(m) = w_quality * Q(m) - w_cost * C(m)/C_max - w_lat * L(m)/L_max - risk(m)

Policy adjustments: MAX_EFFICIENCY doubles ``w_cost``; MAX_QUALITY doubles
``w_quality``; FASTEST multiplies ``w_lat`` by 2.5; BALANCED is neutral; AUTO
(and AUTOMATIC) derives from the profile — complexity <= 2 without validation
need goes straight to SINGLE, otherwise BALANCED weights apply.

Explicit economy rule: a fanned-out mode is eliminated when its orchestrator
overhead in USD (``C(m) - C(single)``) exceeds its quality gain scaled by the
(effective) quality weight, i.e. ``overhead > gain * w_quality``.  A mode with
no quality gain over SINGLE is always eliminated (pure overhead).

Budget rule: modes whose expected cost exceeds ``budget`` are eliminated;
SINGLE is always kept (cheapest available) with a rationale noting the
overrun.  No benchmark numbers are invented here — quality comes from the
caller-supplied candidate scores.
"""

from __future__ import annotations

from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

MODES: tuple[str, str, str] = ("SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI")

COST_MULTIPLIER: dict[str, float] = {
    "SINGLE": 1.0,
    "SAME_MODEL_MULTI": 2.2,
    "MULTI_MODEL_MULTI": 3.2,
}

LATENCY_MULTIPLIER: dict[str, float] = {
    "SINGLE": 1.0,
    "SAME_MODEL_MULTI": 2.4,
    "MULTI_MODEL_MULTI": 3.5,
}

SAME_MODEL_QUALITY_BONUS = 0.08
MULTI_MODEL_QUALITY_BONUS = 0.12

DEFAULT_STRATEGY_WEIGHTS: dict[str, float] = {
    "quality": 1.0,
    "cost": 0.10,
    "latency": 0.02,
}

RISK_PENALTY: dict[str, dict[str, float]] = {
    "high": {"SINGLE": 0.0, "SAME_MODEL_MULTI": 0.06, "MULTI_MODEL_MULTI": 0.12},
    "medium": {"SINGLE": 0.0, "SAME_MODEL_MULTI": 0.02, "MULTI_MODEL_MULTI": 0.04},
    "low": {"SINGLE": 0.0, "SAME_MODEL_MULTI": 0.0, "MULTI_MODEL_MULTI": 0.0},
}

_POLICY_ALIASES: dict[str, str] = {
    "AUTO": "AUTO",
    "AUTOMATIC": "AUTO",
    "BALANCED": "BALANCED",
    "MAX_QUALITY": "MAX_QUALITY",
    "QUALITY": "MAX_QUALITY",
    "MAX_EFFICIENCY": "MAX_EFFICIENCY",
    "EFFICIENCY": "MAX_EFFICIENCY",
    "ECONOMY": "MAX_EFFICIENCY",
    "FASTEST": "FASTEST",
    "SPEED": "FASTEST",
    "MANUAL": "MANUAL",
}


def normalize_policy(policy: Any) -> str:
    """Map routing strategies / legacy profiles to a strategy-selection policy."""
    if policy is None:
        return "AUTO"
    token = str(getattr(policy, "value", policy)).strip().upper()
    if token in _POLICY_ALIASES:
        return _POLICY_ALIASES[token]
    return "AUTO"


def _profile_value(profile: Any, key: str, default: Any = None) -> Any:
    if profile is None:
        return default
    if isinstance(profile, Mapping):
        return profile.get(key, default)
    value = getattr(profile, key, default)
    if callable(value):
        return default
    enum_value = getattr(value, "value", None)
    if enum_value is not None and not isinstance(value, (bool, int, float)):
        return enum_value
    return value


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _domain_count(profile: Any) -> int:
    """Distinct non-general domains: primary + secondaries (multi counts 2+)."""
    primary = str(_profile_value(profile, "primary_domain", "general") or "general").lower()
    secondary = _profile_value(profile, "secondary_domains", []) or []
    if isinstance(secondary, str):
        secondary = [secondary]
    try:
        secondaries = [str(getattr(d, "value", d)).lower() for d in list(secondary)]
    except TypeError:
        secondaries = []
    if primary == "multi":
        return max(2, len([d for d in secondaries if d != "general"]))
    domains = {primary} | set(secondaries)
    domains.discard("general")
    return max(1, len(domains)) if domains else 1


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
    if number != number or number in (float("inf"), float("-inf")):  # NaN / inf
        return default
    return number


def _best_candidate(candidates: list[Any]) -> dict[str, float]:
    """Base quality/cost/latency from the best-scoring candidate summary."""
    if not candidates:
        return {"quality": 0.5, "cost": 0.01, "latency_ms": 1000.0, "model_id": ""}
    scored: list[tuple[float, Any]] = []
    for candidate in candidates:
        score = _to_float(
            _candidate_field(candidate, ("score", "quality", "bench_score", "total"), 0.5),
            0.5,
        )
        scored.append((score, candidate))
    scored.sort(key=lambda item: (-item[0], str(_candidate_field(item[1], ("model_id", "id", "name"), ""))))
    best_score, best = scored[0]
    cost = _to_float(_candidate_field(best, ("expected_cost", "cost_estimate", "cost", "cost_usd"), 0.01), 0.01)
    latency_ms = _to_float(
        _candidate_field(best, ("expected_latency_ms", "latency_estimate", "latency_ms", "latency"), 1000.0),
        1000.0,
    )
    return {
        "quality": max(0.0, min(1.0, best_score)),
        "cost": max(0.0, cost),
        "latency_ms": max(0.0, latency_ms),
        "model_id": str(_candidate_field(best, ("model_id", "id", "name"), "")),
    }


def _strategy_weights(weights: Mapping[str, Any] | None, policy: str) -> dict[str, float]:
    effective = dict(DEFAULT_STRATEGY_WEIGHTS)
    if weights:
        aliases = {
            "quality": ("quality", "q", "bench", "w_quality"),
            "cost": ("cost", "c", "w_cost"),
            "latency": ("latency", "lat", "l", "w_latency"),
        }
        for key, names in aliases.items():
            for name in names:
                if name in weights and weights[name] is not None:
                    value = _to_float(weights[name], effective[key])
                    if value >= 0:
                        effective[key] = value
                    break
    if policy == "MAX_EFFICIENCY":
        effective["cost"] *= 2.0
    elif policy == "MAX_QUALITY":
        effective["quality"] *= 2.0
    elif policy == "FASTEST":
        effective["latency"] *= 2.5
    return effective


class StrategyChoice(BaseModel):
    """Selected execution strategy with auditable rationale."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    mode: str = "SINGLE"
    expected_quality: float = Field(ge=0.0, le=1.0)
    expected_cost: float = Field(ge=0.0)
    expected_latency_s: float = Field(ge=0.0)
    rationale: str = Field(min_length=1)
    alternatives: list[dict[str, Any]] = Field(default_factory=list)
    utility: float = 0.0

    @field_validator("mode", mode="before")
    @classmethod
    def _normalize_mode(cls, v: Any) -> str:
        token = str(getattr(v, "value", v)).strip().upper()
        if token not in MODES:
            raise ValueError(f"unknown strategy mode: {v!r}")
        return token


def select_strategy(
    profile: Any,
    candidates: list[Any] | None,
    policy: Any = "AUTO",
    budget: float | None = None,
    weights: Mapping[str, Any] | None = None,
) -> StrategyChoice:
    """Select SINGLE vs SAME_MODEL_MULTI vs MULTI_MODEL_MULTI execution.

    ``profile`` is a :class:`TaskProfile` (or mapping with the same keys);
    ``candidates`` are ranked candidate summaries carrying at least a score
    plus ``expected_cost`` / ``expected_latency_ms``; ``policy`` is a routing
    policy token; ``budget`` an optional USD cap; ``weights`` overrides the
    documented utility weights.
    """
    normalized_policy = normalize_policy(policy)
    complexity = int(_to_float(_profile_value(profile, "complexity", 3), 3))
    needs_validation = _as_bool(_profile_value(profile, "needs_validation", False))
    risk_level = str(_profile_value(profile, "risk_level", "low") or "low").lower()
    if risk_level not in RISK_PENALTY:
        risk_level = "low"
    n_domains = _domain_count(profile)
    base = _best_candidate(list(candidates or []))
    q, base_cost, base_lat_ms = base["quality"], base["cost"], base["latency_ms"]

    qualities = {
        "SINGLE": q,
        "SAME_MODEL_MULTI": min(1.0, q + SAME_MODEL_QUALITY_BONUS * float(needs_validation)),
        "MULTI_MODEL_MULTI": min(
            1.0, q + MULTI_MODEL_QUALITY_BONUS * float(needs_validation and n_domains >= 2)
        ),
    }
    costs = {mode: round(base_cost * COST_MULTIPLIER[mode], 6) for mode in MODES}
    latencies = {mode: round(base_lat_ms / 1000.0 * LATENCY_MULTIPLIER[mode], 6) for mode in MODES}

    auto_single = normalized_policy in ("AUTO",) and complexity <= 2 and not needs_validation
    if normalized_policy == "MANUAL":
        choice = StrategyChoice(
            mode="SINGLE",
            expected_quality=qualities["SINGLE"],
            expected_cost=costs["SINGLE"],
            expected_latency_s=latencies["SINGLE"],
            rationale=(
                f"MANUAL override: single-model passthrough for {base['model_id'] or 'the chosen model'}; "
                "no orchestrated fan-out is applied."
            ),
            alternatives=[],
            utility=qualities["SINGLE"],
        )
        return choice

    effective_policy = "BALANCED" if normalized_policy == "AUTO" else normalized_policy
    w = _strategy_weights(weights, effective_policy)
    cost_max = max(costs.values()) or 1.0
    lat_max = max(latencies.values()) or 1.0

    budget_limit: float | None = None
    if budget is not None and not isinstance(budget, bool):
        try:
            candidate_budget = float(budget)
            if candidate_budget >= 0:
                budget_limit = candidate_budget
        except (TypeError, ValueError):
            budget_limit = None

    alternatives: list[dict[str, Any]] = []
    eligible_modes: list[str] = []
    for mode in MODES:
        gain = qualities[mode] - qualities["SINGLE"]
        overhead = costs[mode] - costs["SINGLE"]
        eliminated: str | None = None
        if mode != "SINGLE" and gain <= 0:
            eliminated = (
                f"no quality gain over SINGLE (+{gain:.3f}); "
                f"orchestrator overhead of ${overhead:.6f} is unjustified"
            )
        elif mode != "SINGLE" and overhead > gain * w["quality"]:
            eliminated = (
                f"orchestrator overhead ${overhead:.6f} exceeds quality gain "
                f"{gain:.3f} x quality_weight {w['quality']:.3f}"
            )
        elif budget_limit is not None and costs[mode] > budget_limit and mode != "SINGLE":
            eliminated = (
                f"expected cost ${costs[mode]:.6f} exceeds budget ${budget_limit:.6f}"
            )
        utility = (
            w["quality"] * qualities[mode]
            - w["cost"] * (costs[mode] / cost_max)
            - w["latency"] * (latencies[mode] / lat_max)
            - RISK_PENALTY[risk_level][mode]
        )
        alternatives.append(
            {
                "mode": mode,
                "utility": round(utility, 6),
                "expected_quality": round(qualities[mode], 6),
                "expected_cost": costs[mode],
                "expected_latency_s": latencies[mode],
                "eliminated": eliminated,
            }
        )
        if eliminated is None:
            eligible_modes.append(mode)

    if auto_single:
        winner = "SINGLE"
        rationale = (
            f"AUTO policy with simple task (complexity {complexity}, "
            "no validation need): SINGLE avoids orchestration overhead."
        )
    else:
        eligible = [a for a in alternatives if a["mode"] in eligible_modes] or [
            a for a in alternatives if a["mode"] == "SINGLE"
        ]
        winner_entry = max(eligible, key=lambda a: (a["utility"], -COST_MULTIPLIER[a["mode"]]))
        winner = winner_entry["mode"]
        reasons: list[str] = []
        if normalized_policy == "AUTO":
            reasons.append("AUTO derived BALANCED weights")
        if budget_limit is not None and costs[winner] > budget_limit:
            reasons.append(
                f"cheapest available although ${costs[winner]:.6f} exceeds budget ${budget_limit:.6f}"
            )
        if RISK_PENALTY[risk_level][winner] > 0:
            reasons.append(f"risk {risk_level} penalised fan-out")
        gain = qualities[winner] - qualities["SINGLE"]
        if winner == "SINGLE":
            reasons.append(
                f"best utility {winner_entry['utility']:.4f} at quality "
                f"{qualities[winner]:.3f}, cost ${costs[winner]:.6f}, "
                f"latency {latencies[winner]:.3f}s"
            )
        else:
            reasons.append(
                f"quality gain +{gain:.3f} justifies {COST_MULTIPLIER[winner]:.1f}x cost "
                f"overhead (utility {winner_entry['utility']:.4f}; quality "
                f"{qualities[winner]:.3f}, cost ${costs[winner]:.6f}, "
                f"latency {latencies[winner]:.3f}s)"
            )
        rationale = f"{effective_policy} policy selects {winner}: " + "; ".join(reasons) + "."

    winning = next(a for a in alternatives if a["mode"] == winner)
    return StrategyChoice(
        mode=winner,
        expected_quality=qualities[winner],
        expected_cost=costs[winner],
        expected_latency_s=latencies[winner],
        rationale=rationale,
        alternatives=alternatives,
        utility=winning["utility"],
    )


__all__ = [
    "MODES",
    "COST_MULTIPLIER",
    "LATENCY_MULTIPLIER",
    "SAME_MODEL_QUALITY_BONUS",
    "MULTI_MODEL_QUALITY_BONUS",
    "DEFAULT_STRATEGY_WEIGHTS",
    "RISK_PENALTY",
    "StrategyChoice",
    "normalize_policy",
    "select_strategy",
]
