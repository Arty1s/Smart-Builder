"""Deterministic model routing (two stages, zero AI calls).

Stage 1 — hard filters (ARCHITECTURE.md §Routing principle):
    enabled; provider enabled + healthy; capability superset; context window;
    tool support; entitlement allows mode; budget fits estimate; rate limit ok.

Stage 2 — ranking:
    quality-threshold filter per profile, then
    ``score = w_q*bench + w_rel*success_rate - w_cost*cost - w_lat*latency``.
    ECONOMY = cheapest eligible above threshold, QUALITY = best benchmark,
    SPEED = lowest latency, BALANCED = weighted score.

The router accepts a plain ``list[dict]`` (tests / mocks) or a SQLAlchemy
session; the session path uses ORM classes when available and falls back to
reflecting ``*model*`` tables via SQLAlchemy inspection.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from typing import Any, Mapping, Sequence

from pydantic import Field, field_validator

try:  # package import (normal application path)
    from .analyzer import (
        CAPABILITY_ALIASES,
        EntitlementTier,
        ExecutionMode,
        OptimizationProfile,
        StrictModel,
        TaskAnalysis,
        hybridmethod,
    )
except ImportError:  # direct-file import in unit tests
    from analyzer import (  # type: ignore
        CAPABILITY_ALIASES,
        EntitlementTier,
        ExecutionMode,
        OptimizationProfile,
        StrictModel,
        TaskAnalysis,
        hybridmethod,
    )

# --------------------------------------------------------------------------- #
# Contracts
# --------------------------------------------------------------------------- #


class CandidateScore(StrictModel):
    model_id: str
    score: float
    cost_estimate: float = Field(ge=0)
    latency_estimate: float = Field(ge=0)
    rationale: str
    bench_score: float = Field(default=0.0, ge=0, le=1)
    reliability: float = Field(default=0.0, ge=0, le=1)


class RoutingDecision(StrictModel):
    selected_model_id: str
    model_id: str = ""  # execution-engine alias, kept in sync by route()
    candidates: list[CandidateScore] = Field(default_factory=list)
    explanation_human_readable: str = ""
    estimated_cost: float = Field(ge=0)
    profile: OptimizationProfile = OptimizationProfile.BALANCED
    mode: ExecutionMode = ExecutionMode.SINGLE
    rejected: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("rejected", mode="before")
    @classmethod
    def _rejected_list(cls, v: Any) -> list[dict[str, Any]]:
        return list(v or [])

    def model_post_init(self, __context: Any) -> None:
        if not self.model_id:
            object.__setattr__(self, "model_id", self.selected_model_id)


class Rejection(StrictModel):
    model_id: str
    reason: str


# --------------------------------------------------------------------------- #
# Tuning constants
# --------------------------------------------------------------------------- #

PROFILE_THRESHOLDS: dict[str, float] = {
    "ECONOMY": 0.50,
    "BALANCED": 0.60,
    "QUALITY": 0.80,
    "SPEED": 0.50,
}

PROFILE_WEIGHTS: dict[str, dict[str, float]] = {
    "ECONOMY": {"quality": 0.20, "reliability": 0.10, "cost": 0.60, "latency": 0.10},
    "BALANCED": {"quality": 0.40, "reliability": 0.20, "cost": 0.20, "latency": 0.20},
    "QUALITY": {"quality": 0.70, "reliability": 0.20, "cost": 0.05, "latency": 0.05},
    "SPEED": {"quality": 0.20, "reliability": 0.10, "cost": 0.10, "latency": 0.60},
}

TIER_LEVEL: dict[str, int] = {"BASIC": 0, "PRO": 1, "ULTRA": 2}
MODE_MIN_TIER: dict[str, str] = {
    "SINGLE": "BASIC",
    "SAME_MODEL_MULTI": "PRO",
    "MULTI_MODEL_MULTI": "ULTRA",
    "AUTO": "BASIC",
}

CATEGORY_ALIASES: dict[str, tuple[str, ...]] = {
    "coding": ("coding", "code", "code_generation", "software_engineering"),
    "math": ("math", "mathematics"),
    "structured_output": ("structured_output", "structured", "json", "classification"),
    "reasoning": ("reasoning", "analysis", "logic"),
    "instruction_following": ("instruction_following", "writing", "planning"),
    "knowledge": ("knowledge", "qa", "question_answering", "science", "mmlu"),
    "summarization": ("summarization", "summary"),
    "extraction": ("extraction", "parse"),
    "translation": ("translation", "translate"),
    "tool_use": ("tool_use", "tools", "function_calling"),
    "long_context": ("long_context", "longcontext"),
    "safety": ("safety", "compliance"),
    "qa": ("qa", "knowledge"),
    "general": ("general", "overall", "average", "all"),
}

# Aliases for fields that different model-registry implementations use.
_ID_KEYS = ("model_id", "id", "name", "model_name", "slug")
_PROVIDER_KEYS = ("provider_id", "provider", "provider_name", "providerId")
_CAPABILITY_KEYS = ("capabilities", "supported_capabilities", "tags", "skills")
_CONTEXT_KEYS = ("context_window", "context_window_tokens", "max_context_tokens", "context_length")
_TOOL_KEYS = ("supports_tools", "tool_support", "supports_tool_use", "function_calling")
_BENCH_KEYS = ("benchmarks", "benchmark_scores", "bench_scores", "bench", "scores", "eval_scores")
_SUCCESS_KEYS = ("success_rate", "reliability", "uptime", "success", "availability")
_LATENCY_KEYS = ("latency_ms", "avg_latency_ms", "p50_latency_ms", "latency", "avg_latency_s")
_COST_TASK_KEYS = (
    "cost_per_task", "estimated_cost", "cost_estimate", "price_per_task", "cost", "price",
)
_INPUT_COST_KEYS = (
    "input_cost_per_1k_tokens", "input_cost_per_1k", "cost_per_1k_input", "prompt_cost_per_1k",
    "input_cost_per_million", "input_cost_per_1m", "price_input", "input_price",
)
_OUTPUT_COST_KEYS = (
    "output_cost_per_1k_tokens", "output_cost_per_1k", "cost_per_1k_output", "completion_cost_per_1k",
    "output_cost_per_million", "output_cost_per_1m", "price_output", "output_price",
)
_MIN_TIER_KEYS = ("min_tier", "minimum_tier", "required_tier", "entitlement_tier", "tier")
_LIMIT_KEYS = ("rate_limited", "is_rate_limited", "quota_exceeded", "rate_limit_exceeded")


# --------------------------------------------------------------------------- #
# Small normalization helpers (pure)
# --------------------------------------------------------------------------- #


def enum_value(value: Any, enum_cls: type, default: Any) -> Any:
    """Coerce enums / strings / dicts to a member of ``enum_cls``."""
    if isinstance(value, enum_cls):
        return value
    raw = getattr(value, "value", value)
    text = str(raw).strip().upper()
    try:
        return enum_cls(text)
    except (ValueError, TypeError):
        return default


def _as_mapping(obj: Any) -> dict[str, Any]:
    if isinstance(obj, Mapping):
        return dict(obj)
    if hasattr(obj, "model_dump"):
        try:
            return dict(obj.model_dump())
        except Exception:
            pass
    # SQLAlchemy Row / RowMapping
    if hasattr(obj, "_mapping"):
        try:
            return dict(obj._mapping)
        except Exception:
            pass
    if hasattr(obj, "keys") and callable(obj.keys):
        try:
            return {key: getattr(obj, key) for key in obj.keys()}
        except Exception:
            pass
    try:
        return {k: v for k, v in vars(obj).items() if not k.startswith("_")}
    except TypeError:
        return {}


def _first(data: Mapping[str, Any], keys: Sequence[str], default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return default


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _to_int(value: Any, default: int = 0) -> int:
    return int(_to_float(value, float(default)))


def _bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "ok", "healthy", "enabled", "active"}
    return bool(value)


def _health_flag(value: Any) -> bool:
    """Provider health: only explicit unhealthy markers are treated as down."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() not in {
            "unhealthy", "down", "disabled", "inactive", "failed", "error", "offline", "false", "0"
        }
    return bool(value)


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [p.strip() for p in re.split(r"[,\s]+", value) if p.strip()]
    if isinstance(value, Mapping):
        return [str(k) for k, v in value.items() if _bool(v, True)]
    if isinstance(value, (list, tuple, set, frozenset)):
        out: list[str] = []
        for item in value:
            if isinstance(item, Mapping):
                name = item.get("name") or item.get("id")
                if name:
                    out.append(str(name))
            elif item:
                out.append(str(item))
        return out
    return [str(value)]


def _canonical_capability(value: str) -> str:
    token = re.sub(r"[^a-z0-9_]", "_", value.strip().lower()).strip("_")
    for canonical, aliases in CAPABILITY_ALIASES.items():
        if token in aliases:
            return canonical
    return token


def _capability_satisfied(required: str, available: set[str]) -> bool:
    if required in available:
        return True
    if "all" in available or "general" in available and required in {"chat", "qa", "reasoning"}:
        return True
    required_aliases = set(CAPABILITY_ALIASES.get(required, ())) | {required}
    return bool(required_aliases & available)


def _price_per_1k(value: Any, key: str) -> float:
    price = _to_float(value, 0.0)
    if "million" in key or "1m" in key:
        return price / 1000.0
    if "per_token" in key:
        return price * 1000.0
    return price  # already per-1k


def _bench_for(candidate: dict[str, Any], category: str) -> float:
    raw_map = _first(candidate, _BENCH_KEYS, None)
    if isinstance(raw_map, str):
        try:
            raw_map = json.loads(raw_map)
        except (TypeError, ValueError):
            raw_map = None
    raw: Any = None
    if isinstance(raw_map, Mapping):
        aliases = CATEGORY_ALIASES.get(category, (category,))
        for key in aliases:
            if key in raw_map:
                raw = raw_map[key]
                break
        if raw is None:
            for key in ("overall", "average", "quality", "score", "all"):
                if key in raw_map:
                    raw = raw_map[key]
                    break
    else:
        alias_value = _first(candidate, ("bench_score", "quality_score", "benchmark_score", "quality"))
        raw = alias_value if alias_value is not None else raw_map
    score = _to_float(raw, 0.70)  # no benchmark data => neutral assumption
    if score > 1.0:  # 0..100 scale
        score /= 100.0
    return max(0.0, min(1.0, score))


def _normalize_candidate(obj: Any) -> dict[str, Any] | None:
    data = _as_mapping(obj)
    model_id = _first(data, _ID_KEYS)
    if model_id is None or str(model_id).strip() == "":
        return None

    provider_raw = _first(data, _PROVIDER_KEYS, {})
    provider = _as_mapping(provider_raw) if not isinstance(provider_raw, (str, int)) else {"id": provider_raw}
    provider_enabled = _bool(
        _first(provider, ("enabled", "is_enabled", "active"), True), True
    )
    if isinstance(provider_raw, str):
        provider_id = provider_raw
    else:
        provider_id = str(_first(provider, ("id", "provider_id", "name"), "") or "")

    caps_data = _first(data, _CAPABILITY_KEYS, None)
    capabilities = {_canonical_capability(c) for c in _string_list(caps_data)}

    tools_raw = _first(data, _TOOL_KEYS, None)
    if tools_raw is None:
        supports_tools: bool | None = None
    else:
        supports_tools = _bool(tools_raw, False) or bool({"tools", "function_calling"} & capabilities)

    context_window = _to_int(_first(data, _CONTEXT_KEYS, 0), 0)
    latency_raw = _first(data, _LATENCY_KEYS, 1000.0)
    latency = _to_float(latency_raw, 1000.0)
    if any("latency_s" in str(k) for k in _LATENCY_KEYS if k in data) and latency < 100:
        latency *= 1000.0

    success_raw = _first(data, _SUCCESS_KEYS, 0.90)
    success = _to_float(success_raw, 0.90)
    if success > 1.0:
        success /= 100.0
    success = max(0.0, min(1.0, success))

    input_key = next((k for k in _INPUT_COST_KEYS if k in data), "input_cost_per_1k_tokens")
    output_key = next((k for k in _OUTPUT_COST_KEYS if k in data), "output_cost_per_1k_tokens")
    input_per_1k = _price_per_1k(_first(data, _INPUT_COST_KEYS, 0.0), input_key)
    output_per_1k = _price_per_1k(_first(data, _OUTPUT_COST_KEYS, 0.0), output_key)
    cost_per_task_raw = _first(data, _COST_TASK_KEYS, None)

    status = str(_first(data, ("status", "verification_status", "state"), "") or "").upper()
    enabled = _bool(_first(data, ("enabled", "is_enabled", "active", "is_active"), True), True)
    if status in {"DISABLED", "INACTIVE", "BROKEN"}:
        enabled = False

    rate_limited = _bool(_first(data, _LIMIT_KEYS, False), False)
    remaining = _first(data, ("rate_limit_remaining", "quota_remaining"), None)
    if isinstance(remaining, (int, float)) and remaining <= 0:
        rate_limited = True

    tier = enum_value(_first(data, _MIN_TIER_KEYS, "BASIC"), EntitlementTier, EntitlementTier.BASIC)
    allowed_raw = _first(data, ("allowed_tiers", "allowed_entitlements"), None)
    allowed_tiers = {enum_value(t, EntitlementTier, EntitlementTier.ULTRA).value for t in _string_list(allowed_raw)} if allowed_raw else set()

    return {
        "model_id": str(model_id),
        "provider_id": provider_id,
        "enabled": enabled,
        "provider_enabled": provider_enabled,
        "provider_healthy": _health_flag(
            _first(provider, ("healthy", "is_healthy", "health", "status"), True)
        ),
        "capabilities": capabilities,
        "capabilities_declared": caps_data is not None,
        "context_window": context_window,
        "supports_tools": supports_tools,
        "input_per_1k": input_per_1k,
        "output_per_1k": output_per_1k,
        "cost_per_task": _to_float(cost_per_task_raw, 0.0) if cost_per_task_raw is not None else None,
        "latency_ms": max(0.0, latency),
        "success_rate": success,
        "bench_score": _bench_for(data, ""),
        "min_tier": tier.value,
        "allowed_tiers": allowed_tiers,
        "rate_limited": rate_limited,
        "raw": data,
    }


def _candidates_from_session(session: Any) -> list[dict[str, Any]]:
    """Extract model rows from a SQLAlchemy session (or session-like object)."""
    rows: list[Any] = []

    # 1) Prefer known ORM classes from app.models when available.
    try:
        import app.models as models  # type: ignore
    except Exception:
        models = None
    if models is not None:
        for name in ("ModelRegistry", "RegisteredModel", "LLMModel", "Model"):
            cls = getattr(models, name, None)
            if cls is None:
                continue
            try:
                query = session.query(cls)
                rows = list(query.all())
                if rows:
                    break
            except Exception:
                continue

    # 2) Reflect any table whose name mentions "model".
    if not rows:
        try:
            from sqlalchemy import MetaData, Table, inspect, select

            bind = session.get_bind() if hasattr(session, "get_bind") else getattr(session, "bind", None)
            if bind is not None:
                inspector = inspect(bind)
                for table_name in inspector.get_table_names():
                    if "model" not in table_name.lower():
                        continue
                    table = Table(table_name, MetaData(), autoload_with=bind)
                    found = list(session.execute(select(table)).mappings().all())
                    if found:
                        rows = found
                        break
        except Exception:
            rows = []

    return [normalized for row in rows if (normalized := _normalize_candidate(row)) is not None]


def _resolve_candidates(source: Any) -> list[dict[str, Any]]:
    if source is None:
        return []
    if callable(source) and not hasattr(source, "query"):
        try:
            source = source()
        except Exception:
            return []
    if isinstance(source, Mapping):
        source = source.get("models") or source.get("candidates") or source.get("results") or []
    if isinstance(source, (str, bytes)):
        source = [source]
    if isinstance(source, (list, tuple, set, frozenset)):
        return [n for item in source if (n := _normalize_candidate(item)) is not None]
    if isinstance(source, Iterable) and not hasattr(source, "query"):
        try:
            return [n for item in source if (n := _normalize_candidate(item)) is not None]
        except TypeError:
            pass
    # SQLAlchemy session / session-like object.
    if hasattr(source, "query") or hasattr(source, "execute"):
        return _candidates_from_session(source)
    normalized = _normalize_candidate(source)
    return [normalized] if normalized else []


def _policy_parts(policy: Any) -> tuple[OptimizationProfile, dict[str, Any]]:
    if isinstance(policy, Mapping):
        data = dict(policy)
    else:
        data = {}
        for key in ("profile", "optimization_profile", "optimizationProfile", "mode", "value"):
            value = getattr(policy, key, None)
            if value is not None:
                data[key] = value
        if enum_value(policy, OptimizationProfile, None) is not None:
            data["profile"] = policy
    profile = enum_value(
        _first(data, ("profile", "optimization_profile", "optimizationProfile", "mode", "value")),
        OptimizationProfile,
        OptimizationProfile.BALANCED,
    )
    return profile, data


def _budget_limit(budget: Any) -> float | None:
    if budget is None:
        return None
    if isinstance(budget, Mapping):
        raw = _first(budget, ("remaining_usd", "max_usd", "budget_usd", "budget", "limit"), None)
    else:
        raw = getattr(budget, "remaining_usd", budget)
    number = _to_float(raw, -1.0)
    return number if number >= 0 else None


def _task_token_count(tasks: Any) -> int:
    if tasks is None:
        return 0
    if hasattr(tasks, "tasks") and not isinstance(tasks, Mapping):
        tasks = getattr(tasks, "tasks")
    if isinstance(tasks, (str, Mapping)) or hasattr(tasks, "model_dump"):
        items = [tasks]
    else:
        try:
            items = list(tasks)
        except TypeError:
            items = [tasks]
    total = 0
    for item in items:
        data = _as_mapping(item)
        text = " ".join(
            str(data.get(key) or "")
            for key in ("description", "expected_output", "intent", "expected_deliverable", "prompt", "inputs")
        )
        criteria = data.get("acceptance_criteria") or []
        if isinstance(criteria, (list, tuple)):
            text += " " + " ".join(str(c) for c in criteria)
        total += max(1, len(text) // 4)
    return total


def _estimate_cost(candidate: dict[str, Any], input_tokens: int, output_tokens: int) -> float:
    if candidate["cost_per_task"] is not None:
        return max(0.0, candidate["cost_per_task"])
    cost = (
        input_tokens / 1000.0 * candidate["input_per_1k"]
        + output_tokens / 1000.0 * candidate["output_per_1k"]
    )
    return max(0.0, round(cost, 6))


def _cost_norm(cost: float, scale: float) -> float:
    return min(1.0, cost / scale) if scale > 0 else 0.0


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #


class ModelRouter:
    """Route a task to the least expensive model that satisfies the contract."""

    @hybridmethod
    def route(
        self,
        analysis: TaskAnalysis | Mapping[str, Any],
        task_or_tasks: Any = None,
        policy: Any = OptimizationProfile.BALANCED,
        budget: Any = None,
        db_session_or_candidate_list: Any = None,
        *,
        entitlement: Any = None,
    ) -> RoutingDecision:
        # -- inputs --------------------------------------------------------- #
        if isinstance(analysis, TaskAnalysis):
            a = analysis
        elif isinstance(analysis, Mapping):
            a = TaskAnalysis.model_validate(dict(analysis))
        else:
            raise TypeError("analysis must be a TaskAnalysis or a mapping")

        profile, policy_data = _policy_parts(policy)
        mode = enum_value(
            _first(policy_data, ("mode", "execution_mode"), a.recommended_mode),
            ExecutionMode,
            a.recommended_mode,
        )
        tier_raw = _first(
            policy_data,
            ("entitlement", "entitlement_tier", "tier", "user_tier", "user_entitlement"),
            entitlement,
        )
        user_tier = enum_value(tier_raw, EntitlementTier, None)
        threshold = _to_float(
            _first(policy_data, ("quality_threshold", "threshold"), PROFILE_THRESHOLDS[profile.value]),
            PROFILE_THRESHOLDS[profile.value],
        )
        quality_threshold = max(0.0, min(1.0, threshold))
        budget_limit = _budget_limit(budget)

        needed_tokens = a.context_tokens_estimate + _task_token_count(task_or_tasks)
        output_tokens = max(256, a.complexity * 256)
        try:
            task_count = max(1, len(list(task_or_tasks)))
        except TypeError:
            task_count = 1

        required_caps = {_canonical_capability(c) for c in a.required_capabilities}
        needs_tools = bool(a.required_tools) or "tools" in required_caps

        candidates = _resolve_candidates(db_session_or_candidate_list)
        rejected: list[dict[str, Any]] = []
        eligible: list[dict[str, Any]] = []

        # -- Stage 1: hard filters ------------------------------------------ #
        for candidate in candidates:
            reasons: list[str] = []
            if not candidate["enabled"]:
                reasons.append("model disabled")
            if not candidate["provider_enabled"]:
                reasons.append("provider disabled")
            if not candidate["provider_healthy"]:
                reasons.append("provider unhealthy")
            if candidate["capabilities_declared"]:
                for cap in sorted(required_caps):
                    if not _capability_satisfied(cap, candidate["capabilities"]):
                        reasons.append(f"missing capability: {cap}")
            if candidate["context_window"] and candidate["context_window"] < needed_tokens:
                reasons.append(
                    f"context window {candidate['context_window']} < {needed_tokens} tokens needed"
                )
            if needs_tools:
                if candidate["supports_tools"] is False:
                    reasons.append("no tool support")
                elif candidate["supports_tools"] is None and not (
                    {"tools", "function_calling"} & candidate["capabilities"]
                ):
                    reasons.append("tool support not declared")
            if user_tier is not None:
                required_tier = enum_value(
                    MODE_MIN_TIER.get(mode.value, "BASIC"), EntitlementTier, EntitlementTier.BASIC
                )
                if TIER_LEVEL[user_tier.value] < TIER_LEVEL[required_tier.value]:
                    reasons.append(
                        f"entitlement {user_tier.value} does not allow mode {mode.value}"
                    )
                if TIER_LEVEL[user_tier.value] < TIER_LEVEL.get(candidate["min_tier"], 0):
                    reasons.append(f"requires tier {candidate['min_tier']}")
                allowed = candidate["allowed_tiers"]
                if allowed and user_tier.value not in allowed:
                    reasons.append(f"tier {user_tier.value} not in allowed_tiers")
            cost = _estimate_cost(candidate, needed_tokens, output_tokens)
            if budget_limit is not None and cost > budget_limit:
                reasons.append(f"cost ${cost:.6f} exceeds budget ${budget_limit:.6f}")
            if candidate["rate_limited"]:
                reasons.append("rate limited / quota exhausted")

            if reasons:
                rejected.append({"model_id": candidate["model_id"], "reason": "; ".join(reasons)})
                continue

            bench = _bench_for(candidate["raw"], a.task_category)
            if bench < quality_threshold:
                rejected.append(
                    {
                        "model_id": candidate["model_id"],
                        "reason": f"bench {bench:.3f} below {profile.value} threshold {quality_threshold:.3f}",
                    }
                )
                continue

            candidate["cost_estimate"] = cost
            candidate["bench"] = bench
            candidate["reliability"] = candidate["success_rate"]
            candidate["latency"] = candidate["latency_ms"]
            eligible.append(candidate)

        # -- Stage 2: profile-weighted ranking ------------------------------ #
        if not eligible:
            sample = ", ".join(c["model_id"] for c in candidates[:5]) or "none"
            explanation = (
                f"No eligible model for category {a.task_category!r} under {profile.value} "
                f"profile (threshold {quality_threshold:.2f}). Evaluated: {sample}. "
                + (
                    "First rejection: "
                    + rejected[0]["model_id"]
                    + " — "
                    + rejected[0]["reason"]
                    if rejected
                    else "Candidate list was empty."
                )
            )
            raise ValueError(explanation)

        scale = max(budget_limit or 0.0, max(c["cost_estimate"] for c in eligible), 0.01)
        weights = PROFILE_WEIGHTS[profile.value]
        scored: list[CandidateScore] = []
        for candidate in eligible:
            score = (
                weights["quality"] * candidate["bench"]
                + weights["reliability"] * candidate["reliability"]
                - weights["cost"] * _cost_norm(candidate["cost_estimate"], scale)
                - weights["latency"] * min(1.0, candidate["latency"] / 3000.0)
            )
            rationale = (
                f"enabled, provider healthy; capabilities satisfied; context "
                f"{candidate['context_window'] or 'unknown'}>={needed_tokens}; "
                f"bench {candidate['bench']:.3f}>={quality_threshold:.3f}; "
                f"cost ${candidate['cost_estimate']:.6f}; latency {candidate['latency']:.0f}ms"
            )
            scored.append(
                CandidateScore(
                    model_id=candidate["model_id"],
                    score=round(score, 6),
                    cost_estimate=candidate["cost_estimate"],
                    latency_estimate=round(candidate["latency"], 3),
                    rationale=rationale,
                    bench_score=candidate["bench"],
                    reliability=candidate["reliability"],
                )
            )

        def sort_key(item: CandidateScore) -> tuple[Any, ...]:
            bench = item.bench_score
            if profile == OptimizationProfile.ECONOMY:
                return (item.cost_estimate, -bench, item.latency_estimate, item.model_id)
            if profile == OptimizationProfile.QUALITY:
                return (-bench, -item.reliability, item.cost_estimate, item.model_id)
            if profile == OptimizationProfile.SPEED:
                return (item.latency_estimate, item.cost_estimate, item.model_id)
            return (-item.score, item.cost_estimate, item.model_id)

        scored.sort(key=sort_key)
        selected = scored[0]
        total_cost = round(selected.cost_estimate * task_count, 6)

        rejection_note = ""
        if rejected:
            examples = "; ".join(
                f"{r['model_id']} ({r['reason']})" for r in rejected[:3]
            )
            rejection_note = f" Rejected {len(rejected)}: {examples}."
        reason_text = {
            "ECONOMY": "least expensive model meeting the quality threshold",
            "QUALITY": "highest benchmark score for the task category",
            "SPEED": "lowest estimated latency",
            "BALANCED": "best weighted quality/reliability/cost/latency score",
        }[profile.value]
        explanation = (
            f"{profile.value} routing: {len(candidates)} evaluated, {len(scored)} eligible. "
            f"Selected {selected.model_id!r} because it is the {reason_text} "
            f"(bench {selected.bench_score:.3f}, cost ${selected.cost_estimate:.6f}/task, "
            f"latency {selected.latency_estimate:.0f}ms).{rejection_note} "
            f"Estimated total for {task_count} task(s): ${total_cost:.6f}."
        )

        return RoutingDecision(
            selected_model_id=selected.model_id,
            model_id=selected.model_id,
            candidates=scored,
            explanation_human_readable=explanation,
            estimated_cost=total_cost,
            profile=profile,
            mode=mode,
            rejected=rejected,
        )


route = ModelRouter.route

__all__ = [
    "CandidateScore",
    "RoutingDecision",
    "Rejection",
    "ModelRouter",
    "PROFILE_THRESHOLDS",
    "PROFILE_WEIGHTS",
    "route",
    "enum_value",
]
