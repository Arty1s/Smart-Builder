"""Graph-aware estimation for execution strategies.

Every number in a :class:`StrategyEstimate` is either derived from evidence the
caller supplied (candidate pricing, benchmarks, success history, plan tasks) or
explicitly labelled as a *prior* in ``assumptions``.  Unknown pricing is
propagated as ``None`` -- it is never silently converted to zero.

Cost model (per agent)::

    agent_cost = (input_tokens * input_price + output_tokens * output_price) / 1e6

The token stream is multiplied by a role-specific *context duplication*
factor (planner 0.6x, worker 1.0x, reviewer 1.3x).  Multi-agent modes add a
planning step (0.3x a worker) and a validation step (0.25x a worker) and are
scaled by a retry factor ``min(3, 1 / max(success, 0.4))``.

Latency is the longest path of the dependency DAG built from ``plan_tasks``:
parallel batches contribute ``max``, never ``sum``.  Each node contributes its
agent latency plus validation time.  Without a DAG we use the documented
1/2/3 sequential-layer prior.

Success probability uses diminishing returns from an independent-agent model
with explicit caps.  Quality is the best observed candidate quality plus an
orchestration gain that is only granted when the profile needs validation
(and spans two domains for multi-model fan-out).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

MODES: tuple[str, str, str] = ("SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI")

# Documented priors.  Every use appends an "prior" assumption.
DEFAULT_SUCCESS_PRIOR = 0.85
DEFAULT_QUALITY_PRIOR = 0.50
DEFAULT_INPUT_TOKENS = 1000
DEFAULT_OUTPUT_TOKENS = 500
DEFAULT_AGENT_LATENCY_MS = 1500.0

ROLE_CONTEXT_MULTIPLIER: dict[str, float] = {
    "planner": 0.6,
    "worker": 1.0,
    "reviewer": 1.3,
}
VALIDATION_COST_RATIO = 0.25
PLANNING_COST_RATIO = 0.30
VALIDATION_LATENCY_RATIO = 0.25

SUCCESS_CAP: dict[str, float] = {
    "SINGLE": 1.0,
    "SAME_MODEL_MULTI": 0.97,
    "MULTI_MODEL_MULTI": 0.98,
}
SUCCESS_EXPONENT: dict[str, float] = {
    "SINGLE": 1.0,
    "SAME_MODEL_MULTI": 1.3,
    "MULTI_MODEL_MULTI": 1.5,
}
QUALITY_GAIN: dict[str, float] = {
    "SINGLE": 0.0,
    "SAME_MODEL_MULTI": 0.08,
    "MULTI_MODEL_MULTI": 0.12,
}
QUALITY_CAP = 0.98
DEPTH_PRIOR: dict[str, int] = {
    "SINGLE": 1,
    "SAME_MODEL_MULTI": 2,
    "MULTI_MODEL_MULTI": 3,
}

# Fallback used *only* when a candidate carries no pricing evidence.  It is a
# documented prior (the same historic multipliers Router v3 used), never a
# substitute for a real measurement -- callers are told via ``assumptions``.
_FALLBACK_COST_MULTIPLIER: dict[str, float] = {
    "SINGLE": 1.0,
    "SAME_MODEL_MULTI": 2.2,
    "MULTI_MODEL_MULTI": 3.2,
}


@dataclass
class StrategyEstimate:
    """Auditable estimate for one execution mode.

    ``expected_cost`` is ``None`` when pricing is unknown.  ``components``
    exposes every intermediate term so a reviewer can recompute the number.
    """

    mode: str
    expected_cost: float | None
    expected_latency_s: float
    expected_quality: float
    success_probability: float
    critical_path_s: float
    components: dict[str, Any] = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "expected_cost": self.expected_cost,
            "expected_latency_s": self.expected_latency_s,
            "expected_quality": self.expected_quality,
            "success_probability": self.success_probability,
            "critical_path_s": self.critical_path_s,
            "components": dict(self.components),
            "assumptions": list(self.assumptions),
        }


# --------------------------------------------------------------------------- #
# Defensive coercion -- never fabricate a measurement.
# --------------------------------------------------------------------------- #


def _field(obj: Any, names: tuple[str, ...], default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
        return default
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _positive_or_none(value: Any) -> float | None:
    number = _number(value)
    return number if number is not None and number >= 0 else None


def _normalize_mode(mode: Any) -> str:
    token = str(getattr(mode, "value", mode)).strip().upper()
    if token not in MODES:
        raise ValueError(f"unknown strategy mode: {mode!r}")
    return token


def _profile_value(profile: Any, key: str, default: Any = None) -> Any:
    return _field(profile, (key,), default)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _domain_count(profile: Any) -> int:
    primary = str(_profile_value(profile, "primary_domain", "general") or "general").lower()
    primary = str(getattr(primary, "value", primary)).lower()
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


def _prices(candidate: Any) -> tuple[float | None, float | None]:
    """Read USD-per-1M prices from a candidate, never defaulting to zero."""
    nested = _field(candidate, ("pricing", "price", "prices"), None)
    sources = [candidate, nested] if nested is not None else [candidate]
    input_price: float | None = None
    output_price: float | None = None
    for source in sources:
        if input_price is None:
            input_price = _positive_or_none(
                _field(
                    source,
                    (
                        "input_price",
                        "in_price",
                        "input_cost",
                        "in_cost",
                        "input_cost_per_1m",
                        "prompt_price_per_1m",
                    ),
                    None,
                )
            )
        if output_price is None:
            output_price = _positive_or_none(
                _field(
                    source,
                    (
                        "output_price",
                        "out_price",
                        "output_cost",
                        "out_cost",
                        "output_cost_per_1m",
                        "completion_price_per_1m",
                    ),
                    None,
                )
            )
    return input_price, output_price


def _candidate_key(candidate: Any) -> tuple[float, str]:
    score = _number(
        _field(candidate, ("score", "quality", "bench_score", "quality_score", "total"), 0.5)
    )
    if score is None:
        score = 0.5
    model_id = str(_field(candidate, ("model_id", "id", "name"), "") or "")
    return (-score, model_id)


def _history_value(history: Any, model_id: str, keys: tuple[str, ...]) -> Any:
    if not isinstance(history, Mapping):
        return None
    scoped: Any = history
    for scope in (model_id, str(model_id)):
        if scope and scope in history and isinstance(history[scope], Mapping):
            scoped = history[scope]
            break
    for key in keys:
        value = _field(scoped, (key,), None)
        if value is not None:
            return value
    return _field(history, keys, None)


def _success_probability(
    profile: Any, candidates: list[Any], history: Any, mode: str, assumptions: list[str]
) -> tuple[float, float, bool]:
    model_id = str(_field(candidates[0], ("model_id", "id", "name"), "") or "") if candidates else ""
    observed = _history_value(
        history,
        model_id,
        ("decayed_success", "success_rate", "success_probability", "success", "p"),
    )
    if observed is None and candidates:
        observed = _field(
            candidates[0], ("success_rate", "success_probability", "decayed_success"), None
        )
    probability = _positive_or_none(observed)
    measured = probability is not None
    if probability is None:
        probability = DEFAULT_SUCCESS_PRIOR
        assumptions.append(
            f"prior success probability {DEFAULT_SUCCESS_PRIOR:g} (no measured success history)"
        )
    probability = min(1.0, max(0.0, probability))
    exponent = SUCCESS_EXPONENT[mode]
    result = 1.0 - (1.0 - probability) ** exponent if mode != "SINGLE" else probability
    result = min(SUCCESS_CAP[mode], result)
    return round(result, 6), probability, measured


def _quality(
    profile: Any, candidates: list[Any], mode: str, assumptions: list[str]
) -> tuple[float, bool]:
    base: float | None = None
    if candidates:
        base = _number(
            _field(
                candidates[0], ("quality", "bench_score", "score", "quality_score", "total"), None
            )
        )
    measured = base is not None
    if base is None:
        base = DEFAULT_QUALITY_PRIOR
        assumptions.append(
            f"prior quality {DEFAULT_QUALITY_PRIOR:g} (no benchmark evidence)"
        )
    needs_validation = _as_bool(_profile_value(profile, "needs_validation", False))
    domains = _domain_count(profile)
    gain = QUALITY_GAIN[mode]
    granted = (
        (needs_validation and mode == "SAME_MODEL_MULTI")
        or (needs_validation and domains >= 2 and mode == "MULTI_MODEL_MULTI")
    )
    if not granted:
        gain = 0.0
    quality = min(QUALITY_CAP, max(0.0, min(1.0, base) + gain))
    if granted:
        assumptions.append(
            f"orchestration quality gain +{gain:g} applied "
            f"(validation={needs_validation}, domains={domains})"
        )
    return round(quality, 6), measured


def _agent_latency_ms(
    candidates: list[Any], history: Any, mode: str, assumptions: list[str]
) -> float:
    """Representative agent latency: p95 when observed, else p50, else prior."""
    candidate = candidates[0] if candidates else None
    model_id = str(_field(candidate, ("model_id", "id", "name"), "") or "") if candidate else ""
    for key in ("p95_ms", "latency_p95_ms", "p95", "expected_latency_ms", "latency_ms", "latency"):
        value = _positive_or_none(_history_value(history, model_id, (key,)))
        if value is None and candidate is not None:
            value = _positive_or_none(_field(candidate, (key,), None))
        if value is not None:
            return value
    assumptions.append(
        f"prior agent latency {DEFAULT_AGENT_LATENCY_MS:g}ms (no p50/p95 history)"
    )
    return DEFAULT_AGENT_LATENCY_MS


def _role_of(task: Any) -> str:
    role = str(
        _field(task, ("agent_role", "role", "kind"), "worker") or "worker"
    ).lower()
    if any(token in role for token in ("plan", "analy", "requirement", "decompos")):
        return "planner"
    if any(token in role for token in ("review", "valid", "verif", "critic", "qa", "check")):
        return "reviewer"
    return "worker"


def _task_latency_ms(
    task: Any,
    candidates: list[Any],
    history: Any,
    assumptions: list[str],
) -> float:
    """Latency for one DAG node, preferring the task's own measured value."""
    for key in ("latency_ms", "est_latency_ms", "expected_latency_ms", "duration_ms", "p95_ms", "p50_ms"):
        value = _positive_or_none(_field(task, (key,), None))
        if value is not None:
            return value
    return _agent_latency_ms(candidates, history, "SINGLE", assumptions)


def _critical_path_s(
    tasks: list[Any],
    candidates: list[Any],
    history: Any,
    assumptions: list[str],
) -> float:
    """Longest path through the DAG. Parallel branches use max, never sum."""
    entries: list[dict[str, Any]] = []
    for raw in tasks:
        task_id = str(_field(raw, ("id", "task_id"), "") or "").strip()
        if not task_id:
            assumptions.append("prior: untagged plan task ignored in critical path")
            continue
        deps = _field(raw, ("dependencies", "depends_on", "deps"), []) or []
        if isinstance(deps, str):
            deps = [deps]
        entries.append(
            {
                "id": task_id,
                "deps": [str(dep).strip() for dep in list(deps) if str(dep).strip()],
                "role": _role_of(raw),
                "task": raw,
            }
        )
    by_id = {entry["id"]: entry for entry in entries}
    valid_deps: dict[str, list[str]] = {}
    for entry in entries:
        clean = [dep for dep in entry["deps"] if dep in by_id and dep != entry["id"]]
        if len(clean) != len(entry["deps"]):
            assumptions.append(
                f"prior: unknown/self dependency ignored for task {entry['id']}"
            )
        valid_deps[entry["id"]] = clean

    indegree = {entry["id"]: len(valid_deps[entry["id"]]) for entry in entries}
    successors: dict[str, list[str]] = {entry["id"]: [] for entry in entries}
    for task_id, deps in valid_deps.items():
        for dep in deps:
            successors[dep].append(task_id)
    ready = [entry["id"] for entry in entries if indegree[entry["id"]] == 0]
    finish: dict[str, float] = {}
    visited = 0
    while ready:
        task_id = ready.pop(0)
        entry = by_id[task_id]
        base = max((finish[dep] for dep in valid_deps[task_id]), default=0.0)
        latency_s = _task_latency_ms(entry["task"], candidates, history, assumptions) / 1000.0
        # Validation is a distinct reviewer node in the plan DAG, so only that
        # role carries the extra validation latency; a worker's latency is not
        # inflated. Parallel workers therefore contribute max, never sum.
        validation_s = (
            latency_s * VALIDATION_LATENCY_RATIO if entry["role"] == "reviewer" else 0.0
        )
        finish[task_id] = base + latency_s + validation_s
        visited += 1
        for child in successors[task_id]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if visited != len(entries):
        assumptions.append("prior: cyclic plan tasks ignored in critical path")
        return round(max(finish.values(), default=0.0), 6)
    assumptions.append("latency from DAG longest path (parallel batches use max)")
    return round(max(finish.values(), default=0.0), 6)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def estimate_mode(
    mode: str,
    *,
    profile: Any,
    candidates: list[Any] | None,
    plan_tasks: list[Any] | None = None,
    history: Any | None = None,
) -> StrategyEstimate:
    """Estimate cost, latency, quality and success for one execution mode.

    ``candidates`` carry pricing (``input_price``/``output_price`` in USD per
    1M tokens), optional benchmarks and optional latency history.  A candidate
    without complete pricing yields ``expected_cost=None``.  ``plan_tasks``
    (dicts or objects with ``id``/``dependencies``/``agent_role``) enable DAG
    critical-path estimation; otherwise a 1/2/3-layer prior is used.
    """
    normalized = _normalize_mode(mode)
    assumptions: list[str] = []
    candidate_list = sorted(list(candidates or []), key=_candidate_key)
    history = history or {}
    needs_validation = _as_bool(_profile_value(profile, "needs_validation", False))
    domains = _domain_count(profile)

    # -- tokens ------------------------------------------------------------ #
    primary = candidate_list[0] if candidate_list else None
    input_tokens = _positive_or_none(
        _field(primary, ("input_tokens", "prompt_tokens"), None)
        if primary is not None
        else None
    )
    if input_tokens is None:
        input_tokens = _positive_or_none(_profile_value(profile, "context_tokens_estimate", None))
    if input_tokens is None or input_tokens <= 0:
        input_tokens = float(DEFAULT_INPUT_TOKENS)
        assumptions.append(f"prior input tokens {DEFAULT_INPUT_TOKENS} (unmeasured)")
    output_tokens = _positive_or_none(
        _field(primary, ("output_tokens", "completion_tokens"), None)
        if primary is not None
        else None
    )
    if output_tokens is None:
        output_tokens = _positive_or_none(_profile_value(profile, "expected_output_tokens", None))
    if output_tokens is None or output_tokens <= 0:
        output_tokens = float(DEFAULT_OUTPUT_TOKENS)
        assumptions.append(f"prior output tokens {DEFAULT_OUTPUT_TOKENS} (unmeasured)")

    # -- success / retry / quality ----------------------------------------- #
    success, raw_success, _success_measured = _success_probability(
        profile, candidate_list, history, normalized, assumptions
    )
    retry = min(3.0, 1.0 / max(raw_success, 0.4))
    retry = round(retry, 6)
    quality, quality_measured = _quality(profile, candidate_list, normalized, assumptions)

    # -- pricing / cost ---------------------------------------------------- #
    components: dict[str, Any] = {
        "mode": normalized,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "retry_factor": retry,
        "needs_validation": needs_validation,
        "domains": domains,
        "pricing_source": "measured" if primary is not None and all(
            value is not None for value in _prices(primary)
        ) else "fallback",
        "n_workers": 1 if normalized == "SINGLE" else 2,
    }
    priced_candidates = [
        candidate for candidate in candidate_list if all(v is not None for v in _prices(candidate))
    ]
    expected_cost: float | None
    if not priced_candidates:
        assumptions.append(
            "prior fallback cost multipliers (no candidate pricing evidence)"
        )
        base_cost: float | None = None
        for candidate in candidate_list:
            base_cost = _positive_or_none(
                _field(candidate, ("expected_cost", "cost_estimate", "cost", "cost_usd"), None)
            )
            if base_cost is not None:
                break
        if base_cost is None:
            expected_cost = None
            assumptions.append(
                "pricing unknown: expected cost is None (never zero)"
            )
        else:
            expected_cost = round(base_cost * _FALLBACK_COST_MULTIPLIER[normalized], 6)
        components["fallback_base_cost"] = base_cost
    else:
        in_price, out_price = _prices(priced_candidates[0])
        assert in_price is not None and out_price is not None
        worker_cost = (
            input_tokens * in_price + output_tokens * out_price
        ) / 1_000_000.0
        secondary_cost = worker_cost
        if normalized == "MULTI_MODEL_MULTI" and len(priced_candidates) > 1:
            second_in, second_out = _prices(priced_candidates[1])
            if second_in is not None and second_out is not None:
                secondary_cost = (
                    input_tokens * second_in + output_tokens * second_out
                ) / 1_000_000.0
            else:
                assumptions.append(
                    "prior: second multi-model candidate reuses primary pricing"
                )
        elif normalized == "MULTI_MODEL_MULTI":
            assumptions.append(
                "prior: only one priced candidate; multi-model uses primary pricing twice"
            )
        planner_cost = worker_cost * ROLE_CONTEXT_MULTIPLIER["planner"]
        reviewer_cost = worker_cost * ROLE_CONTEXT_MULTIPLIER["reviewer"]
        validation_cost = worker_cost * VALIDATION_COST_RATIO
        planning_cost = worker_cost * PLANNING_COST_RATIO
        if normalized == "SINGLE":
            pre_retry = worker_cost
        else:
            # One planner, two worker slots (second from a different model for
            # MULTI_MODEL_MULTI), one reviewer, one validation, one planning
            # step. All terms are explicit so the total is recomputable.
            pre_retry = (
                planner_cost
                + worker_cost
                + secondary_cost
                + reviewer_cost
                + validation_cost
                + planning_cost
            )
        expected_cost = round(pre_retry * retry, 6)
        # Crafted multiplications (tokens near float max) can overflow to inf;
        # an unknown cost must surface as None, never inf (SEC3-003).
        if not math.isfinite(expected_cost):
            expected_cost = None
        components.update(
            {
                "worker_cost": round(worker_cost, 9),
                "secondary_worker_cost": round(secondary_cost, 9),
                "planner_cost": round(planner_cost, 9),
                "reviewer_cost": round(reviewer_cost, 9),
                "validation_cost": round(validation_cost, 9),
                "planning_cost": round(planning_cost, 9),
                "input_price": in_price,
                "output_price": out_price,
            }
        )
        if normalized != "SINGLE":
            assumptions.append(
                "multi-mode adds 0.3x worker planning and 0.25x worker validation"
            )

    # -- latency ----------------------------------------------------------- #
    if plan_tasks:
        critical_path_s = _critical_path_s(
            list(plan_tasks), candidate_list, history, assumptions
        )
        expected_latency_s = critical_path_s
    else:
        agent_latency_s = _agent_latency_ms(candidate_list, history, normalized, assumptions) / 1000.0
        layers = DEPTH_PRIOR[normalized]
        expected_latency_s = round(layers * agent_latency_s, 6)
        critical_path_s = expected_latency_s
        assumptions.append(
            f"prior depth {layers} sequential layer(s) x {agent_latency_s:g}s agent latency "
            "(no plan_tasks supplied)"
        )
    components["critical_path_s"] = critical_path_s
    components["success_probability"] = success
    components["expected_quality"] = quality

    return StrategyEstimate(
        mode=normalized,
        expected_cost=expected_cost,
        expected_latency_s=expected_latency_s,
        expected_quality=quality,
        success_probability=success,
        critical_path_s=critical_path_s,
        components=components,
        assumptions=assumptions,
    )


__all__ = [
    "MODES",
    "StrategyEstimate",
    "estimate_mode",
    "DEFAULT_SUCCESS_PRIOR",
    "DEFAULT_QUALITY_PRIOR",
    "DEFAULT_AGENT_LATENCY_MS",
    "ROLE_CONTEXT_MULTIPLIER",
    "VALIDATION_COST_RATIO",
    "PLANNING_COST_RATIO",
]
