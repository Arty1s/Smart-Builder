"""Deterministic model routing (two stages, zero AI calls).

Stage 1 — hard filters (ARCHITECTURE.md §Routing principle):
    enabled; provider enabled + healthy; capability superset; context window;
    tool support; entitlement allows mode; budget fits estimate; rate limit ok.

Stage 2 — ranking:
    quality-threshold filter per profile, then
    ``score = w_q*bench + w_rel*success_rate - w_cost*cost - w_lat*latency``.
    ECONOMY = cheapest eligible above threshold, QUALITY = best benchmark,
    SPEED = lowest latency, BALANCED = weighted score.

Routing v2 (additive, opt-in) keeps both stages and all four profiles intact and
adds strategies (AUTOMATIC/BALANCED, MAX_QUALITY, MAX_EFFICIENCY, FASTEST and
MANUAL passthrough), a measured-history blend with configurable weights
(``ROUTER_W_BENCH``/``W_OBSERVED``/``W_COST``/``W_LAT``), and a read-only policy
resolver (``policy.py``).  Calls that pass no new keyword retain the exact
legacy profile ranking.

The router accepts a plain ``list[dict]`` (tests / mocks) or a SQLAlchemy
session; the session path uses ORM classes when available and falls back to
reflecting ``*model*`` tables via SQLAlchemy inspection.
"""

from __future__ import annotations

import json
import math
import os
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
    from .history import HistoryStore, Observation, ObservedStats
    from .policy import RoutingStrategy, coerce_strategy, resolve_strategy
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
    from history import HistoryStore, Observation, ObservedStats  # type: ignore
    from policy import RoutingStrategy, coerce_strategy, resolve_strategy  # type: ignore

# Team B intelligence modules are consumed defensively: when absent the router
# falls back to its internal normalization/scoring without changing behavior.
try:  # package import (normal application path)
    from . import eligibility as _eligibility
except Exception:  # pragma: no cover - absent module
    _eligibility = None
try:
    from . import ranking as _ranking
except Exception:  # pragma: no cover - absent module
    _ranking = None
try:
    from . import model_profile as _model_profile
except Exception:  # pragma: no cover - absent module
    _model_profile = None
try:
    from . import system_load as _system_load
except Exception:  # pragma: no cover - absent module
    _system_load = None

# Team A modules (owned alongside this router).
try:  # package import (normal application path)
    from .receipt import ROUTER_VERSION, build_receipt
    from .strategy import select_strategy
    from .task_profile import CATEGORY_TO_DOMAIN
except ImportError:  # direct-file import in unit tests
    from receipt import ROUTER_VERSION, build_receipt  # type: ignore
    from strategy import select_strategy  # type: ignore
    from task_profile import CATEGORY_TO_DOMAIN  # type: ignore

POLICY_WEIGHTS_VERSION = "3.0"

#: Penalty applied to the fallback quality of candidates with no measured
#: benchmark (assumed 0.70) when blending history on the strategy path.
UNCERTAINTY_PENALTY = 0.05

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
    observed_score: float | None = None
    history_status: str = ""


class RoutingDecision(StrictModel):
    selected_model_id: str
    model_id: str = ""  # execution-engine alias, kept in sync by route()
    candidates: list[CandidateScore] = Field(default_factory=list)
    explanation_human_readable: str = ""
    estimated_cost: float = Field(ge=0)
    profile: OptimizationProfile = OptimizationProfile.BALANCED
    mode: ExecutionMode = ExecutionMode.SINGLE
    rejected: list[dict[str, Any]] = Field(default_factory=list)
    # Additive routing-v2 audit fields (defaults keep old callers unchanged).
    strategy: RoutingStrategy = RoutingStrategy.AUTOMATIC
    strategy_source: str = "default"
    eligible: list[str] = Field(default_factory=list)
    rationale: str = ""
    score_breakdown: dict[str, dict[str, Any]] = Field(default_factory=dict)
    observed_history: dict[str, Any] = Field(default_factory=dict)
    # Router-v3 additive fields: decision receipt, versions, execution strategy.
    receipt: dict[str, Any] = Field(default_factory=dict)
    router_version: str = ROUTER_VERSION
    policy_weights_version: str = POLICY_WEIGHTS_VERSION
    execution_strategy: str = "SINGLE"

    @field_validator("rejected", mode="before")
    @classmethod
    def _rejected_list(cls, v: Any) -> list[dict[str, Any]]:
        return list(v or [])

    def model_post_init(self, __context: Any) -> None:
        if not self.model_id:
            object.__setattr__(self, "model_id", self.selected_model_id)
        if not self.rationale:
            object.__setattr__(self, "rationale", self.explanation_human_readable)


class Rejection(StrictModel):
    model_id: str
    reason: str


class ManualModelRejected(ValueError):
    """Raised when MANUAL selection fails validation (map to HTTP 400)."""

    status_code = 400

    def __init__(self, model_id: Any, reasons: Sequence[str] | str) -> None:
        self.model_id = str(model_id)
        self.reasons = [reasons] if isinstance(reasons, str) else list(reasons)
        detail = "; ".join(self.reasons) or "no reason supplied"
        super().__init__(f"manual model {self.model_id!r} rejected: {detail}")


# Backwards-compatible alias for callers that prefer the shorter name.
ManualModelError = ManualModelRejected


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

#: Routing-v2 composite weights.  Env vars are read at call time so tests and
#: deployments can override them without editing this module.
DEFAULT_ROUTING_WEIGHTS: dict[str, float] = {
    "bench": 0.4,
    "observed": 0.3,
    "cost": 0.2,
    "latency": 0.1,
}
ROUTING_WEIGHT_ENV: dict[str, str] = {
    "bench": "ROUTER_W_BENCH",
    "observed": "ROUTER_W_OBSERVED",
    "cost": "ROUTER_W_COST",
    "latency": "ROUTER_W_LAT",
}


def routing_weights(
    overrides: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, float]:
    """Return finite, non-negative composite weights (env first, overrides last)."""
    source: Mapping[str, str] = os.environ if env is None else env
    weights = dict(DEFAULT_ROUTING_WEIGHTS)
    for key, env_name in ROUTING_WEIGHT_ENV.items():
        raw = source.get(env_name)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            value = float(str(raw))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value >= 0:
            weights[key] = value
    if overrides:
        aliases = {
            "bench": ("bench", "quality"),
            "observed": ("observed", "reliability"),
            "cost": ("cost",),
            "latency": ("latency", "lat"),
        }
        for key, names in aliases.items():
            for name in names:
                if name in overrides and overrides[name] is not None:
                    try:
                        value = float(overrides[name])
                    except (TypeError, ValueError):
                        break
                    if math.isfinite(value) and value >= 0:
                        weights[key] = value
                        break
    return weights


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
    # RU-21: bare input_price/output_price are per-1M everywhere else in the
    # platform (estimation._prices, executions candidates).  Treating them as
    # per-1k inflated dispatch cost estimates exactly 1000x.
    if "million" in key or "1m" in key or key in ("input_price", "output_price"):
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
    latency_assumed = not any(k in data for k in _LATENCY_KEYS)
    latency = _to_float(latency_raw, 1000.0)
    if any("latency_s" in str(k) for k in _LATENCY_KEYS if k in data) and latency < 100:
        latency *= 1000.0

    success_raw = _first(data, _SUCCESS_KEYS, 0.90)
    success_assumed = not any(k in data for k in _SUCCESS_KEYS)
    success = _to_float(success_raw, 0.90)
    if success > 1.0:
        success /= 100.0
    success = max(0.0, min(1.0, success))

    # ND-6: select pricing keys by non-None VALUE, not mere presence — a
    # present-but-None per-1k key must not shadow a valid per-1M price.
    input_key = next((k for k in _INPUT_COST_KEYS if data.get(k) is not None), "input_cost_per_1k_tokens")
    output_key = next((k for k in _OUTPUT_COST_KEYS if data.get(k) is not None), "output_cost_per_1k_tokens")
    input_per_1k = _price_per_1k(_first(data, _INPUT_COST_KEYS, 0.0), input_key)
    output_per_1k = _price_per_1k(_first(data, _OUTPUT_COST_KEYS, 0.0), output_key)
    # RU-16: known-pricing evidence.  A price key present but None, or absent,
    # means the cost is UNKNOWN — it must never silently become $0.
    _raw_in_price = _first(data, _INPUT_COST_KEYS, None)
    _raw_out_price = _first(data, _OUTPUT_COST_KEYS, None)
    pricing_known = (
        _raw_in_price is not None
        and _raw_out_price is not None
        and not (isinstance(_raw_in_price, bool) or isinstance(_raw_out_price, bool))
    )
    cost_per_task_raw = _first(data, _COST_TASK_KEYS, None)
    if cost_per_task_raw is not None:
        pricing_known = True

    status = str(_first(data, ("status", "verification_status", "state"), "") or "").upper()
    enabled = _bool(_first(data, ("enabled", "is_enabled", "active", "is_active"), True), True)
    if status in {"DISABLED", "INACTIVE", "BROKEN"}:
        enabled = False

    rate_limited = _bool(_first(data, _LIMIT_KEYS, False), False)
    remaining = _first(data, ("rate_limit_remaining", "quota_remaining"), None)
    if isinstance(remaining, (int, float)) and remaining <= 0:
        rate_limited = True

    # Real-time load snapshot (attached by executions dispatch or computed
    # from the DB session in route()).  Explicit exhaustion signals inside
    # the snapshot merge into the existing hard-filter fields; counts alone
    # never hard-reject here -- they discount score/latency in Stage 2 so a
    # saturated model that is the only option can still be selected.
    system_load = data.get("system_load")
    if not isinstance(system_load, Mapping):
        system_load = None
    else:
        system_load = dict(system_load)
        snap_quota = system_load.get("quota_remaining")
        if system_load.get("rate_limited") is True or (
            isinstance(snap_quota, (int, float)) and snap_quota <= 0
        ):
            rate_limited = True

    tier = enum_value(_first(data, _MIN_TIER_KEYS, "BASIC"), EntitlementTier, EntitlementTier.BASIC)
    allowed_raw = _first(data, ("allowed_tiers", "allowed_entitlements"), None)
    allowed_tiers = {enum_value(t, EntitlementTier, EntitlementTier.ULTRA).value for t in _string_list(allowed_raw)} if allowed_raw else set()

    bench_raw_value = _first(data, _BENCH_KEYS, None)
    bench_assumed = bench_raw_value is None
    # Truly no benchmark data at all (neither registry keys nor the common
    # alias keys): the 0.70 fallback is a pure assumption and is penalized
    # on the strategy path so measured peers rank higher.
    bench_unmeasured = not any(
        k in data for k in (*_BENCH_KEYS, "bench_score", "quality_score", "benchmark_score", "quality")
    )
    is_assumption = bool(bench_assumed or success_assumed or latency_assumed)
    return {
        "model_id": str(model_id),
        "provider_id": provider_id,
        "status": status,
        "enabled": enabled,
        "provider_enabled": provider_enabled,
        "provider_healthy": _health_flag(
            _first(provider, ("healthy", "is_healthy", "health", "status"), True)
        )
        and str((system_load or {}).get("circuit_state") or "").strip().lower() != "open",
        "capabilities": capabilities,
        "capabilities_declared": caps_data is not None,
        "context_window": context_window,
        "supports_tools": supports_tools,
        "input_per_1k": input_per_1k,
        "output_per_1k": output_per_1k,
        "pricing_known": pricing_known,
        "cost_per_task": _to_float(cost_per_task_raw, 0.0) if cost_per_task_raw is not None else None,
        "latency_ms": max(0.0, latency),
        "success_rate": success,
        "bench_score": _bench_for(data, ""),
        "assumptions": {
            "bench": bench_assumed,
            "reliability": success_assumed,
            "latency": latency_assumed,
        },
        "bench_unmeasured": bench_unmeasured,
        "is_assumption": is_assumption,
        "min_tier": tier.value,
        "allowed_tiers": allowed_tiers,
        "rate_limited": rate_limited,
        "system_load": system_load,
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


def _is_session(value: Any) -> bool:
    return hasattr(value, "query") or hasattr(value, "execute")


def _opt_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _hard_filter_reasons(candidate: dict[str, Any], ctx: Mapping[str, Any]) -> list[str]:
    """Stage-1 hard filters, delegated to canonical eligibility."""
    from .canonical_routing import (
        EligibilityRequirements,
        canonical_eligibility,
        normalize_from_candidate,
    )

    ev = normalize_from_candidate(candidate)
    required_caps = ctx.get("required_caps", set())
    needed_tokens = ctx.get("needed_tokens", 2000)
    req = EligibilityRequirements(
        required_capabilities=tuple(required_caps),
        min_context=needed_tokens,
        need_tools=bool(ctx.get("needs_tools", False)),
        budget=ctx.get("budget_limit"),
        hard_budget=ctx.get("budget_limit") is not None and not ctx.get("manual_mode", False),
        needed_tokens=needed_tokens,
        output_tokens=ctx.get("output_tokens", 768),
        user_tier=ctx.get("user_tier"),
        mode=ctx.get("mode"),
        manual_mode=bool(ctx.get("manual_mode", False)),
        reason_style="router",
        unknown_pricing_reason="unknown pricing with budget limit",
    )
    eligible, rejected = canonical_eligibility([ev], req)
    reasons = []
    if rejected:
        reasons = list(rejected[0].reasons)
    # tier gating
    user_tier = ctx.get("user_tier")
    if user_tier is not None:
        try:
            mode = ctx.get("mode")
            required_tier = enum_value(
                MODE_MIN_TIER.get(mode.value, "BASIC"), EntitlementTier, EntitlementTier.BASIC
            )
            if TIER_LEVEL[user_tier.value] < TIER_LEVEL[required_tier.value]:
                reasons.append(f"entitlement {user_tier.value} does not allow mode {mode.value}")
            if TIER_LEVEL[user_tier.value] < TIER_LEVEL.get(candidate.get("min_tier", "BASIC"), 0):
                reasons.append(f"requires tier {candidate.get('min_tier')}")
            allowed = candidate.get("allowed_tiers")
            if allowed and user_tier.value not in allowed:
                reasons.append(f"tier {user_tier.value} not in allowed_tiers")
        except Exception:
            pass
    # map tools reason
    reasons = ["no tool support" if r == "tools required" else r for r in reasons]
    # rate limited direct
    if candidate.get("rate_limited") and "rate limited / quota exhausted" not in reasons:
        reasons.append("rate limited / quota exhausted")
    # dedupe
    out = []
    for r in reasons:
        if r not in out:
            out.append(r)
    return out


def _observation_from_value(
    value: Any,
    model_id: str,
    category: str,
    min_samples: int,
) -> Observation:
    """Normalize an injected observation without inventing missing metrics."""
    if isinstance(value, Observation):
        if value.stats is not None and value.stats.n_samples < min_samples:
            return Observation(None, f"insufficient history ({value.stats.n_samples} samples < {min_samples} required)")
        return value
    data = dict(value) if isinstance(value, Mapping) else {}
    if not data and hasattr(value, "model_dump"):
        try:
            data = dict(value.model_dump())
        except Exception:
            data = {}
    if "stats" in data:
        return _observation_from_value(data["stats"], model_id, category, min_samples)
    n_samples = _to_int(data.get("n_samples"), 0)
    if n_samples < min_samples:
        return Observation(None, f"insufficient history ({n_samples} samples < {min_samples} required)")
    stats = ObservedStats(
        model_id=str(model_id),
        task_category=category,
        success_rate=_opt_float(data.get("success_rate")),
        avg_latency_ms=_opt_float(data.get("avg_latency_ms")),
        avg_cost_usd=_opt_float(data.get("avg_cost_usd")),
        n_samples=n_samples,
        min_samples=min_samples,
        sources=tuple(data.get("sources") or ()),
    )
    return Observation(stats, str(data.get("reason") or ""))


def _resolve_observed(
    stats_source: Any,
    candidates: Sequence[dict[str, Any]],
    category: str,
    min_samples: int,
    session: Any = None,
    aliases: Mapping[str, str] | None = None,
) -> dict[str, Observation]:
    """Get observations per candidate: session lookup or injected mapping."""
    result: dict[str, Observation] = {}
    if stats_source is None and session is not None:
        store = HistoryStore()
        for candidate in candidates:
            result[candidate["model_id"]] = store.observe(
                candidate["model_id"],
                category,
                session=session,
                min_samples=min_samples,
                model_aliases=aliases,
            )
        return result
    if isinstance(stats_source, Mapping):
        for key, value in stats_source.items():
            result[str(key)] = _observation_from_value(value, str(key), category, min_samples)
        return result
    if stats_source is not None:
        try:
            items = list(stats_source)
        except TypeError:
            items = []
        for item in items:
            data = item if isinstance(item, Mapping) else {}
            model_id = str(_first(data, _ID_KEYS) or getattr(item, "model_id", ""))
            if model_id:
                result[model_id] = _observation_from_value(item, model_id, category, min_samples)
    return result


def _candidate_load(candidate: Mapping[str, Any]) -> tuple[float | None, Mapping[str, Any] | None, float]:
    """``(load_score, snapshot, latency_inflation)`` for a normalized candidate.

    ``load_score`` is ``None`` when no snapshot evidence exists; inflation is
    then exactly 1.0 and every downstream adjustment is a no-op.
    """
    snap = candidate.get("system_load")
    if not isinstance(snap, Mapping):
        snap = None
    score: float | None = None
    if _system_load is not None:
        try:
            score = _system_load.candidate_load_score(candidate)
        except Exception:
            score = None
    if score is None and snap is not None:
        raw = snap.get("load_score")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw)):
            score = max(0.0, min(1.0, float(raw)))
    inflation = 1.0 + 2.0 * (1.0 - score) if score is not None else 1.0
    return score, snap, inflation


def _load_multiplier(load_score: float | None) -> float:
    """Score multiplier from load: 1.0 idle/absent .. 0.6 fully saturated."""
    if load_score is None:
        return 1.0
    return 0.6 + 0.4 * max(0.0, min(1.0, float(load_score)))


def _attach_load_from_session(candidates: list[dict[str, Any]], session: Any) -> None:
    """Populate missing ``system_load`` snapshots from the live DB (fail-soft)."""
    if _system_load is None or session is None:
        return
    if all(isinstance(c.get("system_load"), Mapping) for c in candidates):
        return
    try:
        ids: list[Any] = []
        for cand in candidates:
            raw_id = (cand.get("raw") or {}).get("id") if isinstance(cand.get("raw"), Mapping) else None
            if raw_id is not None:
                ids.append(raw_id)
        snaps = _system_load.snapshot_from_db(session, ids or None)
    except Exception:
        return
    if not snaps:
        return
    for cand in candidates:
        if isinstance(cand.get("system_load"), Mapping):
            continue
        raw = cand.get("raw") if isinstance(cand.get("raw"), Mapping) else {}
        try:
            snap = snaps.get(int(raw.get("id")))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            snap = None
        if snap is not None:
            cand["system_load"] = snap


def _composite_parts(
    bench: float,
    observed_component: float,
    cost: float,
    latency: float,
    scale: float,
    weights: Mapping[str, float],
) -> tuple[float, dict[str, float]]:
    parts = {
        "bench_component": weights["bench"] * bench,
        "observed_component_weighted": weights["observed"] * observed_component,
        "cost_penalty": -weights["cost"] * _cost_norm(cost, scale),
        "latency_penalty": -weights["latency"] * min(1.0, latency / 3000.0),
    }
    return sum(parts.values()), parts


def _strategy_sort_key(
    strategy: RoutingStrategy | None,
    item: CandidateScore,
    breakdown: Mapping[str, Any],
) -> tuple[Any, ...]:
    # Real-time load tiebreak: among otherwise-equal candidates the less
    # loaded model wins.  Absent evidence defaults to idle (1.0) so legacy
    # orderings are unchanged.
    raw_load = breakdown.get("load_score")
    load_score = (
        max(0.0, min(1.0, float(raw_load)))
        if isinstance(raw_load, (int, float)) and not isinstance(raw_load, bool)
        else 1.0
    )
    if strategy == RoutingStrategy.MAX_QUALITY:
        quality = float(breakdown.get("quality_combined", item.bench_score))
        return (-quality, -item.reliability, item.cost_estimate, -load_score, item.model_id)
    if strategy == RoutingStrategy.MAX_EFFICIENCY:
        quality = float(breakdown.get("quality_combined", item.bench_score))
        return (item.cost_estimate, -quality, -load_score, item.latency_estimate, item.model_id)
    if strategy == RoutingStrategy.FASTEST:
        # RU-07: use the latency actually used in scoring (observed average
        # when available), not the raw candidate latency estimate.
        _used = breakdown.get("latency_ms_used")
        _lat = float(_used) if isinstance(_used, (int, float)) and not isinstance(_used, bool) else item.latency_estimate
        return (_lat, -load_score, item.cost_estimate, item.model_id)
    if strategy == RoutingStrategy.MANUAL:
        return (0.0, item.model_id)
    return (-item.score, -load_score, item.cost_estimate, item.model_id)


def _task_profile_from_analysis(analysis: Any) -> dict[str, Any]:
    """Best-effort routing profile dict from a :class:`TaskAnalysis`.

    Carries every analyzer signal the strategy selector needs; unknown or
    missing values fall back to neutral defaults (never invented metrics).
    """
    data = analysis.model_dump() if hasattr(analysis, "model_dump") else dict(analysis or {})
    category = str(data.get("task_category") or "general").strip().lower()
    primary = str(
        data.get("primary_domain") or CATEGORY_TO_DOMAIN.get(category, "general")
    ).strip().lower()
    secondary = data.get("secondary_domains") or []
    if isinstance(secondary, str):
        secondary = [secondary]
    recommended = str(
        getattr(data.get("recommended_mode"), "value", data.get("recommended_mode", "SINGLE"))
    ).strip().upper()
    if recommended not in {"SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"}:
        recommended = "SINGLE"
    return {
        "intent": str(data.get("intent") or "task"),
        "primary_domain": primary,
        "secondary_domains": [str(d) for d in list(secondary or [])],
        "complexity": data.get("complexity", 3),
        "deliverable": str(data.get("expected_deliverable") or "a complete response"),
        "required_capabilities": list(data.get("required_capabilities") or []),
        "required_tools": list(data.get("required_tools") or []),
        "input_modalities": list(data.get("input_modalities") or ["text"]),
        "output_modality": str(data.get("output_modality") or "text"),
        "context_tokens_estimate": data.get("context_tokens_estimate", 0),
        "reasoning_requirement": data.get("reasoning_requirement", 0.5),
        "accuracy_requirement": data.get("accuracy_requirement", 0.5),
        "creativity_requirement": data.get("creativity_requirement", 0.2),
        "freshness_required": bool(data.get("freshness_required", False)),
        "privacy_level": str(data.get("privacy_level") or "public"),
        "latency_sensitivity": str(data.get("latency_sensitivity") or "low"),
        "budget_sensitivity": str(data.get("budget_sensitivity") or "low"),
        "decomposable": bool(data.get("decomposable", False)),
        "needs_validation": bool(data.get("needs_validation", data.get("needs_research", False))),
        "needs_clarification": bool(data.get("needs_clarification", False)),
        "risk_level": str(data.get("risk_level") or "low"),
        "recommended_strategy": recommended,
        "classification_source": str(data.get("classification_source") or "deterministic"),
        "classification_cost_usd": data.get("classification_cost_usd", 0.0),
    }


def _strategy_policy_token(effective_strategy: Any, profile: Any) -> str:
    """Map the ranking strategy (or legacy profile) to a selection policy."""
    if effective_strategy is None:
        return str(getattr(profile, "value", profile))
    try:
        name = effective_strategy.value
    except AttributeError:
        name = str(effective_strategy)
    return {
        "AUTOMATIC": "AUTO",
        "BALANCED": "BALANCED",
        "MAX_QUALITY": "MAX_QUALITY",
        "MAX_EFFICIENCY": "MAX_EFFICIENCY",
        "FASTEST": "FASTEST",
        "MANUAL": "MANUAL",
    }.get(str(name).upper(), "AUTO")


def _scored_summary(scored: Sequence[Any]) -> list[dict[str, Any]]:
    """Rank-ordered candidate summaries for strategy selection."""
    return [
        {
            "model_id": item.model_id,
            "score": item.score,
            "expected_cost": item.cost_estimate,
            "expected_latency_ms": item.latency_estimate,
            "bench_score": item.bench_score,
            "reliability": item.reliability,
        }
        for item in scored
    ]


def _finalize_v3(
    analysis: Any,
    scored: Sequence[Any],
    rejected: list[dict[str, Any]],
    hard_ok: Sequence[dict[str, Any]],
    budget_limit: float | None,
    weights_override: Mapping[str, Any] | None,
    effective_strategy: Any,
    profile: Any,
) -> tuple[Any, dict[str, Any]]:
    """Run Team-A strategy selection and build the decision receipt.

    Never raises: on any unexpected failure it degrades to a SINGLE strategy
    with an explicit rationale and a minimal receipt.
    """
    task_profile = _task_profile_from_analysis(analysis)
    summary = _scored_summary(scored)
    policy_token = _strategy_policy_token(effective_strategy, profile)
    policy_label = (
        effective_strategy.value
        if effective_strategy is not None and hasattr(effective_strategy, "value")
        else str(getattr(profile, "value", profile))
    )
    # Strategy selection uses the documented utility defaults; only an
    # explicit caller weight override is forwarded (routing blend weights
    # rank models, they do not price orchestration).
    strategy_weights = dict(weights_override) if weights_override else None
    try:
        choice = select_strategy(task_profile, summary, policy_token, budget_limit, strategy_weights)
    except Exception as exc:  # defensive: strategy must never break routing
        choice = {
            "mode": "SINGLE",
            "expected_quality": summary[0]["score"] if summary else 0.0,
            "expected_cost": summary[0]["expected_cost"] if summary else 0.0,
            "expected_latency_s": (summary[0]["expected_latency_ms"] / 1000.0) if summary else 0.0,
            "rationale": f"strategy selection degraded to SINGLE: {type(exc).__name__}",
            "alternatives": [],
        }
    snapshot = {
        candidate["model_id"]: (
            None if candidate.get("assumptions", {}).get("bench") else round(candidate.get("bench", 0.0), 6)
        )
        for candidate in hard_ok
    }
    try:
        receipt = build_receipt(
            task_profile, policy_label, choice, list(scored), list(rejected),
            ROUTER_VERSION, snapshot,
        )
    except Exception:
        receipt = {
            "task_type": task_profile.get("primary_domain", "general"),
            "complexity": task_profile.get("complexity", 3),
            "capabilities": task_profile.get("required_capabilities", []),
            "policy": str(policy_label),
            "strategy": "SINGLE",
            "selected": [],
            "candidates": [],
            "rejected": [],
            "est_cost": 0.0,
            "est_latency_s": 0.0,
            "confidence": 0.05,
            "tradeoffs": "routing completed; receipt degraded to minimal record.",
            "router_version": ROUTER_VERSION,
            "benchmark_snapshot": {},
            "created_at": "",
        }
    return choice, receipt


def _choice_mode(choice: Any) -> str:
    if isinstance(choice, Mapping):
        return str(choice.get("mode", "SINGLE")).upper()
    return str(getattr(choice, "mode", "SINGLE")).upper()


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #


def _policy_strategy_hint(policy: Any) -> RoutingStrategy | None:
    """Only explicit strategy tokens become strategies; legacy profiles stay profiles."""
    if isinstance(policy, RoutingStrategy):
        return policy
    if isinstance(policy, str):
        token = policy.strip().upper()
        if token in {"AUTOMATIC", "MAX_QUALITY", "MAX_EFFICIENCY", "FASTEST", "MANUAL"}:
            return coerce_strategy(token)
    return None


def _sample_gate(min_samples: Any) -> int:
    if min_samples is not None:
        try:
            return max(1, int(min_samples))
        except (TypeError, ValueError):
            return 5
    try:
        return max(1, int(str(os.getenv("ROUTER_MIN_SAMPLES", "5")).strip() or 5))
    except (TypeError, ValueError):
        return 5


class ModelRouter:
    """Deterministic router: hard filters, then profile or strategy ranking."""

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
        strategy: Any = None,
        user_strategy: Any = None,
        organization_id: Any = None,
        db_session: Any = None,
        observed_stats: Any = None,
        min_samples: int | None = None,
        weights: Mapping[str, Any] | None = None,
        manual_model_id: Any = None,
        use_policy: bool = False,
        user_id: Any = None,
    ) -> RoutingDecision:
        # -- inputs --------------------------------------------------------- #
        if isinstance(analysis, TaskAnalysis):
            a = analysis
        elif isinstance(analysis, Mapping):
            _adict = {k: v for k, v in dict(analysis).items() if k in TaskAnalysis.model_fields}
            # WV-B3: stage capabilities from planner templates (validation,
            # summarization) are routing intents, not TaskAnalysis
            # capabilities — drop unknown tokens instead of failing validation.
            _caps = _adict.get("required_capabilities")
            if isinstance(_caps, (list, tuple)):
                try:
                    from .analyzer import KNOWN_CAPABILITIES as _KC

                    _adict["required_capabilities"] = [c for c in _caps if c in _KC]
                except Exception:
                    pass
            a = TaskAnalysis.model_validate(_adict)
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

        # -- strategy resolution (opt-in; legacy calls keep profile ranking) -- #
        hinted = _policy_strategy_hint(policy)
        requested_strategy = _first(
            policy_data,
            ("strategy", "routing_strategy", "selection_strategy", "user_strategy"),
            None,
        )
        policy_org = _first(policy_data, ("organization_id", "org_id"), None)
        effective_org = organization_id if organization_id is not None else policy_org
        preference = user_strategy if user_strategy is not None else (
            strategy if strategy is not None else (
                hinted if hinted is not None else requested_strategy
            )
        )
        new_path = any(
            value is not None
            for value in (strategy, user_strategy, hinted, requested_strategy, effective_org,
                          db_session, observed_stats, weights, manual_model_id)
        ) or use_policy
        source_candidate = db_session_or_candidate_list
        session_for_lookup = (
            db_session if db_session is not None and _is_session(db_session)
            else source_candidate if _is_session(source_candidate)
            else None
        )
        if new_path:
            resolution = resolve_strategy(
                preference,
                db_session=session_for_lookup,
                organization_id=effective_org,
                default=strategy or requested_strategy or RoutingStrategy.AUTOMATIC,
            )
            effective_strategy: RoutingStrategy | None = resolution.strategy
            strategy_source = resolution.source
            resolution_note = resolution.reason
        else:
            effective_strategy, strategy_source, resolution_note = None, "profile", ""

        candidates = _resolve_candidates(source_candidate)
        # Real-time load: fill missing snapshots from the live DB when a
        # session is available.  Dispatch passes plain candidate lists (with
        # snapshots already attached in executions._routing_candidates), so
        # this is a no-op there; direct session callers get load awareness
        # without changing their call signature.
        _attach_load_from_session(candidates, session_for_lookup)
        filter_ctx = {
            "needed_tokens": needed_tokens,
            "output_tokens": output_tokens,
            "required_caps": required_caps,
            "needs_tools": needs_tools,
            "user_tier": user_tier,
            "mode": mode,
            "budget_limit": budget_limit,
            "manual_mode": effective_strategy == RoutingStrategy.MANUAL,
        }
        rejected: list[dict[str, Any]] = []
        hard_ok: list[dict[str, Any]] = []
        eligible: list[dict[str, Any]] = []

        # -- Stage 1: hard filters ------------------------------------------ #
        for candidate in candidates:
            reasons = _hard_filter_reasons(candidate, filter_ctx)
            if reasons:
                rejected.append({"model_id": candidate["model_id"], "reason": "; ".join(reasons)})
                continue

            cost = _estimate_cost(candidate, needed_tokens, output_tokens)
            bench = _bench_for(candidate["raw"], a.task_category)
            candidate["cost_estimate"] = cost
            candidate["bench"] = bench
            candidate["reliability"] = candidate["success_rate"]
            candidate["latency"] = candidate["latency_ms"]
            hard_ok.append(candidate)
            if bench < quality_threshold:
                rejected.append(
                    {
                        "model_id": candidate["model_id"],
                        "reason": f"bench {bench:.3f} below {profile.value} threshold {quality_threshold:.3f}",
                    }
                )
                continue
            eligible.append(candidate)

        scale = max(
            budget_limit or 0.0,
            max((c["cost_estimate"] for c in (hard_ok or eligible)), default=0.0),
            0.01,
        )
        composite_weights = routing_weights(weights)
        gate = _sample_gate(min_samples)

        # -- MANUAL: validate only the requested model; never substitute --- #
        if effective_strategy == RoutingStrategy.MANUAL:
            manual_raw = manual_model_id if manual_model_id is not None else _first(
                policy_data, ("manual_model_id", "manual", "model_id", "model"), None
            )
            if manual_raw is None:
                raise ManualModelRejected("<none>", ["MANUAL strategy requires manual_model_id"])
            manual_id = str(manual_raw)
            matches = [c for c in hard_ok if c["model_id"] == manual_id]
            if not matches:
                matches = [
                    c for c in hard_ok if str(_first(c["raw"], _ID_KEYS, "")) == manual_id
                ]
            if not matches:
                existing = [
                    c for c in candidates
                    if c["model_id"] == manual_id or str(_first(c["raw"], _ID_KEYS, "")) == manual_id
                ]
                reasons = (
                    _hard_filter_reasons(existing[0], filter_ctx) or ["manual model failed validation"]
                    if existing
                    else ["manual model not found among evaluated candidates"]
                )
                raise ManualModelRejected(manual_id, reasons)
            chosen = matches[0]
            score, parts = _composite_parts(
                chosen["bench"], chosen["bench"], chosen["cost_estimate"], chosen["latency"],
                scale, composite_weights,
            )
            breakdown = {
                manual_id: {
                    "model_id": manual_id,
                    "strategy": RoutingStrategy.MANUAL.value,
                    "manual": True,
                    "weights": dict(composite_weights),
                    "bench": round(chosen["bench"], 6),
                    "is_assumption": bool(chosen.get("is_assumption", False)),
                    "observed_success_rate": None,
                    "history_status": "manual passthrough (hard filters only)",
                    "quality_combined": chosen["bench"],
                    "cost_estimate": chosen["cost_estimate"],
                    "latency_ms_used": chosen["latency"],
                    # Load is annotated for MANUAL but never penalizes or
                    # substitutes the user's explicit choice.
                    "load_score": _candidate_load(chosen)[0],
                    "load_in_flight": (chosen.get("system_load") or {}).get("in_flight") if isinstance(chosen.get("system_load"), Mapping) else None,
                    "load_queued": (chosen.get("system_load") or {}).get("queued") if isinstance(chosen.get("system_load"), Mapping) else None,
                    "load_recent_rpm": (chosen.get("system_load") or {}).get("recent_rpm") if isinstance(chosen.get("system_load"), Mapping) else None,
                    "load_saturated": (chosen.get("system_load") or {}).get("saturated") if isinstance(chosen.get("system_load"), Mapping) else None,
                    **{k: round(v, 6) for k, v in parts.items()},
                    "total": round(score, 6),
                    "eligible": True,
                }
            }
            for entry in rejected:
                breakdown.setdefault(
                    entry["model_id"],
                    {
                        "model_id": entry["model_id"],
                        "strategy": RoutingStrategy.MANUAL.value,
                        "eligible": False,
                        "reason": entry["reason"],
                        "weights": dict(composite_weights),
                    },
                )
            rationale = (
                f"manual selection of {manual_id!r}: hard filters satisfied; "
                f"no automatic substitution performed; bench {chosen['bench']:.3f}, "
                f"cost ${chosen['cost_estimate']:.6f}, latency {chosen['latency']:.0f}ms"
            )
            explanation = (
                f"MANUAL routing (source {strategy_source}): selected {manual_id!r} after "
                f"validating hard filters. {len(candidates)} evaluated, {len(rejected)} rejected. "
                f"{rationale}. Strategy resolution: {resolution_note}."
            )
            manual_scored = [
                CandidateScore(
                    model_id=manual_id,
                    score=round(score, 6),
                    cost_estimate=chosen["cost_estimate"],
                    latency_estimate=round(chosen["latency"], 3),
                    rationale=rationale,
                    bench_score=chosen["bench"],
                    reliability=chosen["reliability"],
                    history_status="manual passthrough",
                )
            ]
            manual_choice, manual_receipt = _finalize_v3(
                a, manual_scored, rejected, [chosen], budget_limit,
                weights, RoutingStrategy.MANUAL, profile,
            )
            return RoutingDecision(
                selected_model_id=manual_id,
                model_id=manual_id,
                candidates=manual_scored,
                explanation_human_readable=explanation,
                rationale=explanation,
                estimated_cost=round(chosen["cost_estimate"] * task_count, 6),
                profile=profile,
                mode=mode,
                rejected=rejected,
                strategy=RoutingStrategy.MANUAL,
                strategy_source=strategy_source,
                eligible=[manual_id],
                score_breakdown=breakdown,
                receipt=manual_receipt,
                router_version=ROUTER_VERSION,
                policy_weights_version=POLICY_WEIGHTS_VERSION,
                execution_strategy=_choice_mode(manual_choice),
            )

        # -- Stage 2: hard-filter survivors only ---------------------------- #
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

        aliases = {
            str(candidate["raw"]["id"]): candidate["model_id"]
            for candidate in candidates
            if candidate["raw"].get("id") is not None
        }
        observations: dict[str, Observation] = {}
        if effective_strategy is not None:
            observations = _resolve_observed(
                observed_stats, eligible, a.task_category, gate, session_for_lookup, aliases
            )

        from .canonical_routing import normalize_from_candidate, canonical_scoring

        scale = max(
            budget_limit or 0.0,
            max((c["cost_estimate"] for c in eligible), default=0.0),
            0.01,
        )

        scored: list[CandidateScore] = []
        breakdown: dict[str, dict[str, Any]] = {}
        load_map: dict[str, float] = {}

        ev_list = []
        history_status_map: dict[str, str] = {}
        observed_component_map: dict[str, float] = {}
        used_latency_map: dict[str, float] = {}
        used_cost_map: dict[str, float] = {}
        for candidate in eligible:
            ev = normalize_from_candidate(candidate)
            ev._candidate = candidate
            bench = candidate["bench"]
            load_score, load_snap, load_inflation = _candidate_load(candidate)
            load_map[candidate["model_id"]] = load_score if load_score is not None else 1.0
            eff_candidate_latency = candidate["latency"] * load_inflation
            observation = observations.get(candidate["model_id"]) if observations else None
            stats = observation.stats if observation is not None else None
            if effective_strategy is None:
                observed_component = bench
                history_status = ""
                used_latency = eff_candidate_latency
                used_cost = candidate["cost_estimate"]
            else:
                if stats is not None and stats.success_rate is not None:
                    observed_component = stats.success_rate
                    history_status = "observed"
                elif stats is not None:
                    observed_component = bench
                    history_status = "observed (success unmeasured; bench-only fallback)"
                elif candidate.get("bench_unmeasured"):
                    observed_component = max(0.0, bench - UNCERTAINTY_PENALTY)
                    history_status = (
                        (observation.reason + "; " if observation is not None and observation.reason else "")
                        + "unmeasured benchmark penalized"
                    )
                else:
                    observed_component = bench
                    history_status = (
                        observation.reason if observation is not None else "insufficient history"
                    )
                used_latency = (
                    stats.avg_latency_ms
                    if stats is not None and stats.avg_latency_ms is not None
                    else candidate["latency"]
                ) * load_inflation
                used_cost = (
                    stats.avg_cost_usd
                    if stats is not None and stats.avg_cost_usd is not None
                    else candidate["cost_estimate"]
                )
            if stats is not None:
                if stats.success_rate is not None:
                    ev.reliability = stats.success_rate
                if stats.avg_latency_ms is not None:
                    ev.latency_ms = stats.avg_latency_ms
                if stats.avg_cost_usd is not None:
                    ev.cost_per_task = stats.avg_cost_usd
                if stats.n_samples:
                    ev.observed_n = stats.n_samples
            ev.history_status = history_status
            history_status_map[candidate["model_id"]] = history_status
            observed_component_map[candidate["model_id"]] = observed_component
            used_latency_map[candidate["model_id"]] = used_latency
            used_cost_map[candidate["model_id"]] = used_cost
            ev_list.append(ev)

        if effective_strategy is None:
            profile_map = {"ECONOMY": "MAX_EFFICIENCY", "QUALITY": "MAX_QUALITY", "SPEED": "FASTEST", "BALANCED": "BALANCED"}
            canonical_policy_str = profile_map.get(profile.value, "BALANCED")
        else:
            canonical_policy_str = effective_strategy.value

        # P1 feedback learning: historical output-quality evidence (domain +
        # complexity specific, org-scoped) and the requesting user's own
        # affinity, when a session is available.  Fail-soft: any error means
        # no feedback influence — identical to pre-learning behaviour.
        _quality_histories: dict[Any, Any] = {}
        _user_affinities: dict[Any, Any] = {}
        if session_for_lookup is not None:
            try:
                from .feedback import quality_history_for_models, user_affinity as _ua_fn

                _pd = str(getattr(a, "primary_domain", "") or "").strip().lower()
                _cat_domain = CATEGORY_TO_DOMAIN.get(
                    str(getattr(a, "task_category", "") or "").lower()
                )
                # Analyzer sets a real primary domain for classified tasks;
                # "general" is the unclassified default, where the category
                # mapping is the better evidence key.
                _domain = _pd if _pd and _pd != "general" else (_cat_domain or _pd)
                _cx = getattr(a, "complexity", None)
                _cx_label = (
                    "simple" if isinstance(_cx, (int, float)) and _cx <= 2
                    else "medium" if isinstance(_cx, (int, float)) and _cx == 3
                    else "complex" if isinstance(_cx, (int, float)) and _cx >= 4
                    else None
                )
                _mids = [
                    ev.model_id_int for ev in ev_list if getattr(ev, "model_id_int", None) is not None
                ]
                if _mids and effective_org is not None:
                    # FD-5: quality history is tenant-scoped — without an org
                    # context we do not borrow other tenants' evidence.
                    _quality_histories = quality_history_for_models(
                        session_for_lookup,
                        _mids,
                        domain=_domain or None,
                        complexity=_cx_label,
                        organization_id=effective_org,
                    )
                    # Fallback: many outcome rows carry no complexity stratum;
                    # domain-level history still counts when the stratum has
                    # no evidence for a model.
                    _missing = [
                        m for m in _mids
                        if (_quality_histories.get(m) or {}).get("raw_score") is None
                    ]
                    if _missing:
                        _fb = quality_history_for_models(
                            session_for_lookup,
                            _missing,
                            domain=_domain or None,
                            complexity=None,
                            organization_id=effective_org,
                        )
                        for _m, _entry in _fb.items():
                            if _entry.get("raw_score") is not None:
                                _quality_histories[_m] = _entry
                    if user_id is not None:
                        for _mid in _mids:
                            try:
                                _ua_entry = _ua_fn(session_for_lookup, user_id, _mid)
                                if _ua_entry.get("affinity") is not None:
                                    _user_affinities[_mid] = _ua_entry["affinity"]
                            except Exception:
                                pass
            except Exception:
                _quality_histories = {}
                _user_affinities = {}
        # Candidates are name-keyed in dispatch ("benchking") while histories
        # are keyed by numeric registry id — alias both ways for the scorer.
        for _ev in ev_list:
            _mid_int = getattr(_ev, "model_id_int", None)
            if _mid_int is not None:
                if _mid_int in _quality_histories:
                    _quality_histories[str(_ev.model_id)] = _quality_histories[_mid_int]
                if _mid_int in _user_affinities:
                    _user_affinities[str(_ev.model_id)] = _user_affinities[_mid_int]

        scored_evs = canonical_scoring(
            ev_list,
            policy=canonical_policy_str,
            budget=budget_limit,
            weights_override=weights,
            input_tokens=needed_tokens,
            output_tokens=output_tokens,
            profile_quality_threshold=quality_threshold,
            quality_history=_quality_histories or None,
            user_affinity=_user_affinities or None,
        )

        composite_weights = routing_weights(weights)

        for ev in scored_evs:
            candidate = ev._candidate
            bench = candidate["bench"]
            load_score, load_snap, load_inflation = _candidate_load(candidate)
            history_status = history_status_map.get(candidate["model_id"], "")
            observed_component = observed_component_map.get(candidate["model_id"], bench)
            used_latency = used_latency_map.get(candidate["model_id"], candidate["latency"] * load_inflation)
            used_cost = used_cost_map.get(candidate["model_id"], candidate["cost_estimate"])
            score = float(ev.score or 0.0)
            cost_norm = _cost_norm(used_cost, scale)
            parts = {
                "bench_component": composite_weights["bench"] * bench,
                "observed_component_weighted": composite_weights["observed"] * observed_component,
                "cost_penalty": -composite_weights["cost"] * cost_norm,
                "latency_penalty": -composite_weights["latency"] * min(1.0, used_latency / 3000.0),
            }
            # Use the CANONICAL components (post-feedback-blend) so the
            # breakdown certifies the same quality the scorer used.
            _qc_q = (ev.components or {}).get("quality")
            _qc_r = (ev.components or {}).get("reliability")
            quality_combined = 0.571 * (float(_qc_q) if _qc_q is not None else (bench or 0.0)) + 0.429 * (float(_qc_r) if _qc_r is not None else (observed_component or 0.0))
            eff_candidate_latency = candidate["latency"] * load_inflation
            rationale = (
                f"enabled, provider healthy; capabilities satisfied; context "
                f"{candidate['context_window'] or 'unknown'}>={needed_tokens}; "
                f"bench {bench:.3f}>={quality_threshold:.3f}; "
                f"cost ${candidate['cost_estimate']:.6f}; latency {eff_candidate_latency:.0f}ms"
            )
            if load_snap is not None and load_score is not None:
                rationale += (
                    f"; real-time load score {load_score:.3f} "
                    f"({load_snap.get('in_flight')} in flight, {load_snap.get('queued')} queued, "
                    f"{load_snap.get('recent_rpm')} recent rpm)"
                )
            if effective_strategy is not None:
                rationale += f"; history: {history_status}; composite score {score:.6f}"
            cs = CandidateScore(
                model_id=candidate["model_id"],
                score=round(score, 6),
                cost_estimate=candidate["cost_estimate"],
                latency_estimate=round(ev.expected_latency_ms if ev.expected_latency_ms is not None else eff_candidate_latency, 3),
                rationale=rationale,
                bench_score=bench,
                reliability=candidate["reliability"],
                observed_score=round(observed_component, 6) if effective_strategy is not None else None,
                history_status=history_status,
            )
            scored.append(cs)
            breakdown[candidate["model_id"]] = {
                "model_id": candidate["model_id"],
                "strategy": (effective_strategy.value if effective_strategy is not None else profile.value),
                "weights": dict(composite_weights),
                "bench": round(bench, 6),
                "is_assumption": bool(candidate.get("is_assumption", False)),
                "observed_success_rate": None,
                "observed_avg_latency_ms": None,
                "observed_avg_cost_usd": None,
                "history_n_samples": 0,
                "history_status": history_status,
                "observed_component": round(observed_component, 6),
                "quality_combined": round(quality_combined, 6),
                "cost_estimate": candidate["cost_estimate"],
                "cost_usd_used": used_cost,
                "pricing_known": bool(candidate.get("pricing_known", True)),
                "latency_ms_used": used_latency,
                "load_score": load_score,
                "load_in_flight": load_snap.get("in_flight") if isinstance(load_snap, Mapping) else None,
                "load_queued": load_snap.get("queued") if isinstance(load_snap, Mapping) else None,
                "load_recent_rpm": load_snap.get("recent_rpm") if isinstance(load_snap, Mapping) else None,
                "load_provider_in_flight": load_snap.get("provider_in_flight") if isinstance(load_snap, Mapping) else None,
                "load_saturated": load_snap.get("saturated") if isinstance(load_snap, Mapping) else None,
                "load_latency_inflation": round(load_inflation, 6),
                "quality_history_score": (ev.components or {}).get("quality_history_score"),
                "quality_history_confidence": (ev.components or {}).get("quality_history_confidence"),
                "user_affinity": (ev.components or {}).get("user_affinity"),
                **{k: round(v, 6) for k, v in parts.items()},
                "total": round(score, 6),
                "eligible": True,
            }
            obs = observations.get(candidate["model_id"]) if observations else None
            st = obs.stats if obs is not None else None
            breakdown[candidate["model_id"]]["observed_success_rate"] = st.success_rate if st is not None else None
            breakdown[candidate["model_id"]]["observed_avg_latency_ms"] = st.avg_latency_ms if st is not None else None
            breakdown[candidate["model_id"]]["observed_avg_cost_usd"] = st.avg_cost_usd if st is not None else None
            breakdown[candidate["model_id"]]["history_n_samples"] = st.n_samples if st is not None else 0

        if effective_strategy is not None:
            for entry in rejected:
                breakdown.setdefault(entry["model_id"], {
                    "model_id": entry["model_id"],
                    "strategy": effective_strategy.value,
                    "eligible": False,
                    "reason": entry["reason"],
                    "weights": dict(composite_weights),
                })
        if effective_strategy is None:
            breakdown = {}
        selected = scored[0] if scored else None
        total_cost = round(selected.cost_estimate * task_count, 6)

        rejection_note = ""
        if rejected:
            examples = "; ".join(f"{r['model_id']} ({r['reason']})" for r in rejected[:3])
            rejection_note = f" Rejected {len(rejected)}: {examples}."

        if effective_strategy is None:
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
        else:
            reason_text = {
                RoutingStrategy.AUTOMATIC: "best benchmark/observed/cost/latency blend",
                RoutingStrategy.BALANCED: "best benchmark/observed/cost/latency blend",
                RoutingStrategy.MAX_QUALITY: "highest combined benchmark and observed quality",
                RoutingStrategy.MAX_EFFICIENCY: "lowest cost per task among eligible models",
                RoutingStrategy.FASTEST: "lowest latency among eligible models",
            }[effective_strategy]
            selected_breakdown = breakdown.get(selected.model_id, {})
            explanation = (
                f"{effective_strategy.value} routing (source {strategy_source}): "
                f"{len(candidates)} evaluated, {len(eligible)} eligible. "
                f"Selected {selected.model_id!r} because it is the {reason_text} "
                f"(bench {selected.bench_score:.3f}, observed {selected.observed_score}, "
                f"history: {selected.history_status or 'insufficient history'}, "
                f"cost ${selected.cost_estimate:.6f}/task, "
                f"latency {selected.latency_estimate:.0f}ms, "
                f"score {selected.score:.6f}). Weights: "
                f"bench={composite_weights['bench']}, observed={composite_weights['observed']}, "
                f"cost={composite_weights['cost']}, latency={composite_weights['latency']}. "
                f"Score breakdown recorded for all {len(scored)} eligible candidates."
                f"{rejection_note} Strategy resolution: {resolution_note}. "
                f"Estimated total for {task_count} task(s): ${total_cost:.6f}."
            )

        strategy_choice, receipt = _finalize_v3(
            a, scored, rejected, hard_ok, budget_limit,
            weights, effective_strategy, profile,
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
            strategy=effective_strategy or RoutingStrategy.AUTOMATIC,
            strategy_source=strategy_source,
            eligible=[item.model_id for item in scored],
            rationale=explanation,
            score_breakdown=breakdown,
            observed_history={
                model_id: observation.to_dict() for model_id, observation in observations.items()
            },
            receipt=receipt,
            router_version=ROUTER_VERSION,
            policy_weights_version=POLICY_WEIGHTS_VERSION,
            execution_strategy=_choice_mode(strategy_choice),
        )


route = ModelRouter.route

__all__ = [
    "CandidateScore",
    "RoutingDecision",
    "Rejection",
    "ManualModelRejected",
    "ManualModelError",
    "ModelRouter",
    "PROFILE_THRESHOLDS",
    "PROFILE_WEIGHTS",
    "DEFAULT_ROUTING_WEIGHTS",
    "POLICY_WEIGHTS_VERSION",
    "UNCERTAINTY_PENALTY",
    "routing_weights",
    "route",
    "enum_value",
]
