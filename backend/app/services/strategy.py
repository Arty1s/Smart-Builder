"""Execution-strategy selection for Router v3 (Team A).

Strategy choice is made by comparing :func:`~app.services.estimation.estimate_mode`
results, not static per-mode multipliers.  Every estimate carries its own
assumptions; unmeasured inputs are labelled as priors and unknown pricing is
propagated as ``None`` rather than zero.

Utility model (all terms configurable via ``weights``)::

    U(m) = w_q * Q(m) + w_p * P(m) - w_c * C(m)/C_max - w_l * L(m)/L_max

Policy adjustments: MAX_EFFICIENCY raises ``w_c`` (and lowers ``w_q``), MAX_QUALITY
raises ``w_q``, FASTEST raises ``w_l``, BALANCED is neutral. AUTO derives weights
from the profile and sends simple tasks straight to SINGLE.

Explicit economy rule: a fanned-out mode is eliminated when it has no quality
gain over SINGLE or when its overhead exceeds ``gain * w_q``.  Explicit economy
rule #2: SINGLE wins when the best fan-out's utility advantage is at most
``SINGLE_ADVANTAGE_EPSILON`` (0.02) or when the cheapest estimate exceeds half
the budget.  No benchmark numbers are invented here.
"""

from __future__ import annotations

from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .estimation import MODES, estimate_mode

SINGLE_ADVANTAGE_EPSILON = 0.02
BUDGET_TIGHT_FRACTION = 0.5

DEFAULT_STRATEGY_WEIGHTS: dict[str, float] = {
    "quality": 1.0,
    "success": 1.0,
    "cost": 0.10,
    "latency": 0.02,
}

RISK_PENALTY: dict[str, dict[str, float]] = {
    # High-risk tasks keep fan-out suppressed even though it improves the
    # (diminishing-returns) success probability -- the risk penalty must exceed
    # that reliability gain for a single agent to remain the safe choice.
    "high": {"SINGLE": 0.0, "SAME_MODEL_MULTI": 0.12, "MULTI_MODEL_MULTI": 0.24},
    "medium": {"SINGLE": 0.0, "SAME_MODEL_MULTI": 0.04, "MULTI_MODEL_MULTI": 0.08},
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


def _to_float(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def _sensitivity(profile: Any, key: str) -> str:
    value = _profile_value(profile, key, "low")
    token = str(getattr(value, "value", value) or "low").strip().lower()
    return token if token in ("low", "medium", "high") else "low"


def _strategy_weights(
    weights: Mapping[str, Any] | None, policy: str, profile: Any = None
) -> dict[str, float]:
    """Resolve policy weights; AUTO adapts them from profile sensitivities."""
    effective = dict(DEFAULT_STRATEGY_WEIGHTS)
    if policy == "MAX_EFFICIENCY":
        effective["quality"] *= 0.5
        effective["cost"] *= 5.0
    elif policy == "MAX_QUALITY":
        effective["quality"] *= 2.0
    elif policy == "FASTEST":
        effective["latency"] *= 2.5
    elif policy == "AUTO" and profile is not None:
        if _sensitivity(profile, "latency_sensitivity") == "high":
            effective["latency"] *= 2.0
        if _sensitivity(profile, "budget_sensitivity") == "high":
            effective["cost"] *= 3.0
        accuracy = _to_float(_profile_value(profile, "accuracy_requirement", 0.5), 0.5)
        complexity = int(_to_float(_profile_value(profile, "complexity", 3), 3))
        if accuracy >= 0.7 or complexity >= 4:
            effective["quality"] *= 1.25
    if weights:
        aliases = {
            "quality": ("quality", "q", "bench", "w_quality"),
            "success": ("success", "p", "reliability", "w_success"),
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
    return effective


class StrategyChoice(BaseModel):
    """Selected execution strategy with auditable rationale and estimates."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    mode: str = "SINGLE"
    expected_quality: float = Field(ge=0.0, le=1.0)
    expected_cost: float = Field(ge=0.0)
    expected_latency_s: float = Field(ge=0.0)
    rationale: str = Field(min_length=1)
    alternatives: list[dict[str, Any]] = Field(default_factory=list)
    utility: float = 0.0
    # Additive estimate fields (frozen interface extension).
    success_probability: float = Field(default=0.85, ge=0.0, le=1.0)
    critical_path_s: float = Field(default=0.0, ge=0.0)
    components: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)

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

    Candidate pricing, benchmarks and success history are passed through to
    :func:`estimate_mode`.  ``budget`` is an optional USD cap used by the
    explicit "budget tight -> SINGLE" rule.
    """
    normalized_policy = normalize_policy(policy)
    complexity = int(_to_float(_profile_value(profile, "complexity", 3), 3))
    needs_validation = _as_bool(_profile_value(profile, "needs_validation", False))
    risk_level = str(_profile_value(profile, "risk_level", "low") or "low").lower()
    if risk_level not in RISK_PENALTY:
        risk_level = "low"

    candidate_list = list(candidates or [])
    estimates = {
        mode: estimate_mode(mode, profile=profile, candidates=candidate_list)
        for mode in MODES
    }
    single_est = estimates["SINGLE"]

    if normalized_policy == "MANUAL":
        return StrategyChoice(
            mode="SINGLE",
            expected_quality=single_est.expected_quality,
            expected_cost=float(single_est.expected_cost or 0.0),
            expected_latency_s=single_est.expected_latency_s,
            rationale=(
                "MANUAL override: single-model passthrough; "
                "no orchestrated fan-out is applied."
            ),
            alternatives=[],
            utility=single_est.expected_quality,
            success_probability=single_est.success_probability,
            critical_path_s=single_est.critical_path_s,
            components=single_est.components,
            assumptions=single_est.assumptions,
        )

    auto_single = normalized_policy == "AUTO" and complexity <= 2 and not needs_validation
    w = _strategy_weights(weights, normalized_policy, profile)
    known_costs = [
        estimate.expected_cost
        for estimate in estimates.values()
        if estimate.expected_cost is not None
    ]
    cost_max = (max(known_costs) if known_costs else 0.0) or 1.0
    latencies = [
        estimate.expected_latency_s
        for estimate in estimates.values()
        if estimate.expected_latency_s is not None
    ]
    lat_max = (max(latencies) if latencies else 0.0) or 1.0

    budget_limit: float | None = None
    if budget is not None and not isinstance(budget, bool):
        try:
            candidate_budget = float(budget)
            if candidate_budget >= 0:
                budget_limit = candidate_budget
        except (TypeError, ValueError):
            budget_limit = None

    alternatives: list[dict[str, Any]] = []
    utilities: dict[str, float] = {}
    eligible_modes: list[str] = []
    for mode in MODES:
        estimate = estimates[mode]
        cost = estimate.expected_cost
        gain = estimate.expected_quality - single_est.expected_quality
        overhead = (
            (cost - float(single_est.expected_cost or 0.0))
            if cost is not None and single_est.expected_cost is not None
            else 0.0
        )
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
        elif budget_limit is not None and cost is not None and cost > budget_limit and mode != "SINGLE":
            eliminated = f"expected cost ${cost:.6f} exceeds budget ${budget_limit:.6f}"
        elif cost is None and mode != "SINGLE":
            eliminated = "pricing unknown: mode excluded under hard cost uncertainty"
        normalized_cost = (float(cost or 0.0) / cost_max) if cost is not None else 1.0
        utility = (
            w["quality"] * estimate.expected_quality
            + w["success"] * estimate.success_probability
            - w["cost"] * normalized_cost
            - w["latency"] * (estimate.expected_latency_s / lat_max)
            - RISK_PENALTY[risk_level][mode]
        )
        utilities[mode] = round(utility, 6)
        alternatives.append(
            {
                "mode": mode,
                "utility": round(utility, 6),
                "expected_quality": estimate.expected_quality,
                "expected_cost": estimate.expected_cost,
                "expected_latency_s": estimate.expected_latency_s,
                "success_probability": estimate.success_probability,
                "critical_path_s": estimate.critical_path_s,
                "assumptions": list(estimate.assumptions),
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
        winner_entry = max(
            eligible,
            key=lambda a: (
                a["utility"],
                -MODES.index(str(a["mode"])),
            ),
        )
        winner = str(winner_entry["mode"])
        reasons: list[str] = []
        if normalized_policy == "AUTO":
            reasons.append("AUTO derived profile-adaptive weights")
        # Explicit rule: prefer SINGLE when the utility advantage is marginal.
        best_fanout = max(
            (a for a in eligible if a["mode"] != "SINGLE"),
            key=lambda a: a["utility"],
            default=None,
        )
        single_utility = utilities["SINGLE"]
        if (
            best_fanout is not None
            and best_fanout["utility"] - single_utility <= SINGLE_ADVANTAGE_EPSILON
        ):
            winner = "SINGLE"
            reasons.append(
                f"delta utility {best_fanout['utility'] - single_utility:.4f} "
                f"<= {SINGLE_ADVANTAGE_EPSILON:g}: SINGLE preferred"
            )
        # Explicit rule: budget tight -> SINGLE.
        cheapest = min(
            (est.expected_cost for est in estimates.values() if est.expected_cost is not None),
            default=None,
        )
        if (
            budget_limit is not None
            and cheapest is not None
            and cheapest > BUDGET_TIGHT_FRACTION * budget_limit
        ):
            winner = "SINGLE"
            reasons.append(
                f"expected cost ${cheapest:.6f} > {BUDGET_TIGHT_FRACTION:g} x "
                f"budget ${budget_limit:.6f}: budget tight, SINGLE forced"
            )
        if winner == "SINGLE" and budget_limit is not None and cheapest is not None:
            if cheapest > budget_limit:
                reasons.append(
                    f"cheapest available although ${cheapest:.6f} exceeds "
                    f"budget ${budget_limit:.6f}"
                )
        if RISK_PENALTY[risk_level][winner] > 0:
            reasons.append(f"risk {risk_level} penalised fan-out")
        estimate = estimates[winner]
        reasons.append(
            f"utility {utilities[winner]:.4f} at quality "
            f"{estimate.expected_quality:.3f}, success {estimate.success_probability:.3f}, "
            f"cost ${estimate.expected_cost if estimate.expected_cost is not None else 'unknown'}, "
            f"latency {estimate.expected_latency_s:.3f}s"
        )
        rationale = f"{normalized_policy} policy selects {winner}: " + "; ".join(reasons) + "."

    winning = estimates[winner]
    winning_utility = utilities[winner]
    return StrategyChoice(
        mode=winner,
        expected_quality=winning.expected_quality,
        expected_cost=float(winning.expected_cost or 0.0),
        expected_latency_s=winning.expected_latency_s,
        rationale=rationale,
        alternatives=alternatives,
        utility=winning_utility,
        success_probability=winning.success_probability,
        critical_path_s=winning.critical_path_s,
        components=winning.components,
        assumptions=winning.assumptions,
    )


__all__ = [
    "MODES",
    "DEFAULT_STRATEGY_WEIGHTS",
    "RISK_PENALTY",
    "SINGLE_ADVANTAGE_EPSILON",
    "BUDGET_TIGHT_FRACTION",
    "StrategyChoice",
    "normalize_policy",
    "select_strategy",
]
