"""Canonical routing decision pipeline.

Single source of truth for eligibility + scoring used by both
``ranking.rank()`` and ``ModelRouter.route()``.  Adapters turn the two
legacy input shapes (``ModelProfile`` and router normalized dict) into a
common :class:`CandidateEvidence`; the same eligibility and scoring
functions then produce identical decisions for identical evidence + policy.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

try:  # package import (normal application path)
    from .ranking import (
        FACTORS,
        _POLICY_ALIASES,
        _STATUS_AVAILABILITY,
        _auto_adapt_weights,
        _calibration_note,
        _dedupe_weights,
        _policy_adjustments,
        _resolve_weights,
        availability_unit as _ranking_availability_unit,
        calibrated_uncertainty_penalty,
        confidence_value,
        cost_unit,
        default_weights as _ranking_default_weights,
        efficiency_quality_threshold,
        end_to_end_latency_ms,
        expected_cost as _ranking_expected_cost,
        latency_value,
        load_latency_inflation,
        normalize_weights,
        observed_n,
        quality_unit,
        reliability_unit,
        retry_factor,
        speed_unit,
        task_fit_unit,
        uncertainty_penalty,
    )
except ImportError:  # pragma: no cover
    from ranking import (  # type: ignore
        FACTORS,
        _POLICY_ALIASES,
        _STATUS_AVAILABILITY,
        _auto_adapt_weights,
        _calibration_note,
        _dedupe_weights,
        _policy_adjustments,
        _resolve_weights,
        availability_unit as _ranking_availability_unit,
        calibrated_uncertainty_penalty,
        confidence_value,
        cost_unit,
        default_weights as _ranking_default_weights,
        efficiency_quality_threshold,
        end_to_end_latency_ms,
        expected_cost as _ranking_expected_cost,
        latency_value,
        load_latency_inflation,
        normalize_weights,
        observed_n,
        quality_unit,
        reliability_unit,
        retry_factor,
        speed_unit,
        task_fit_unit,
        uncertainty_penalty,
    )

__all__ = [
    "CandidateEvidence",
    "Rejection",
    "EligibilityRequirements",
    "normalize_from_profile",
    "normalize_from_candidate",
    "canonical_capability",
    "capability_satisfied",
    "canonical_eligibility",
    "canonical_scoring",
    "manual_eligibility",
    "decide_manual",
    "canonical_decide_manual",
    "default_weights",
]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _first(data: Mapping[str, Any], keys: Sequence[str], default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    for key in keys:
        if key in data:
            return data[key]
    return default


def _load_score(load: Any) -> float | None:
    if isinstance(load, Mapping):
        raw = load.get("load_score")
        value = _to_float(raw)
        if value is None:
            return None
        return _clamp01(value)
    return None


def _status_availability(status: Any) -> float:
    # Missing status is treated as active everywhere (eligibility parity):
    # candidate dicts from some producers omit status entirely.
    text = str(status or "").strip().lower()
    if not text:
        return 1.0
    return _STATUS_AVAILABILITY.get(text, 0.5)


# Capability canonicalization (single source, mirrors router).
def _router_cap_funcs():
    try:
        from .router import _canonical_capability, _capability_satisfied, CAPABILITY_ALIASES
        return _canonical_capability, _capability_satisfied, CAPABILITY_ALIASES
    except Exception:
        try:
            from router import _canonical_capability, _capability_satisfied, CAPABILITY_ALIASES  # type: ignore
            return _canonical_capability, _capability_satisfied, CAPABILITY_ALIASES
        except Exception:
            return None, None, {}


def canonical_capability(value: Any) -> str:
    fn, _, _ = _router_cap_funcs()
    if fn is not None:
        return fn(str(value))
    text = str(value).strip().lower()
    return text


def capability_satisfied(required: str, available: set[str]) -> bool:
    _, fn, _ = _router_cap_funcs()
    if fn is not None:
        return fn(str(required), set(available or set()))
    req = canonical_capability(required)
    avail = {canonical_capability(x) for x in (available or set())}
    if req in avail:
        return True
    if "all" in avail:
        return True
    if req in {"chat", "qa", "reasoning", "knowledge"} and "general" in avail:
        return True
    return False


def _context_reason(style: str, context: Any, required: int) -> str:
    if style == "router":
        return f"context window {context if context else 0} < {required} tokens needed"
    ctx_text = (
        _fmt_tokens(context) if context is not None else "unknown"
    )
    return f"context window {ctx_text} < required {_fmt_tokens(required)}"


def _fmt_tokens(value: Any) -> str:
    try:
        value = int(value)
    except (TypeError, ValueError):
        return "unknown"
    if value > 0 and value % 1000 == 0:
        return f"{value // 1000}k"
    return str(value)


def default_weights() -> dict[str, float]:
    """Weights reading BOTH legacy namespaces (RU-22 consolidation)."""
    weights = _ranking_default_weights()
    # router namespace aliases
    alias_map = {
        "quality": ("ROUTER_W_BENCH", "ROUTER_W_QUALITY"),
        "task_fit": ("ROUTER_W_BENCH", "ROUTER_W_TASK_FIT"),
        "cost": ("ROUTER_W_COST",),
        "speed": ("ROUTER_W_LAT", "ROUTER_W_SPEED"),
        "reliability": ("ROUTER_W_OBSERVED", "ROUTER_W_RELIABILITY"),
        "availability": ("ROUTER_W_AVAILABILITY",),
    }
    for factor, envs in alias_map.items():
        for env_name in envs:
            raw = os.getenv(env_name)
            if raw is None or not str(raw).strip():
                continue
            value = _to_float(raw)
            if value is not None and value >= 0:
                weights[factor] = value
                break
    return weights


# --------------------------------------------------------------------------- #
# Evidence
# --------------------------------------------------------------------------- #


@dataclass
class CandidateEvidence:
    model_id: str
    model_id_int: int | None = None
    name: str = ""
    provider_id: Any = None
    provider_name: str = ""
    status: str = ""
    enabled: bool = True
    provider_enabled: bool = True
    healthy: bool = True
    capabilities: set = field(default_factory=set)
    modalities: set = field(default_factory=set)
    context_window: int | None = None
    supports_tools: bool | None = None
    supports_streaming: bool | None = None
    supports_structured: bool | None = None
    pricing_known: bool = False
    input_cost_per_1m: float | None = None
    output_cost_per_1m: float | None = None
    cost_per_task: float | None = None
    quality: float | None = None
    task_fit: float | None = None
    reliability: float | None = None
    latency_ms: float | None = None
    end_to_end_latency_ms: float | None = None
    observed_n: float = 0.0
    load: Any = None
    is_mock: bool = False
    # extra observed metadata
    bench_unmeasured: bool = False
    # scoring outputs (attached)
    score: float | None = None
    components: dict = field(default_factory=dict)
    expected_cost: float | None = None
    expected_latency_ms: float | None = None
    confidence: float = 0.0
    assumptions: list = field(default_factory=list)
    eligible: bool = True
    history_status: str = ""
    # refs
    _profile: Any = None
    _candidate: Any = None

    def __post_init__(self):
        self.capabilities = set(self.capabilities or set())
        self.modalities = set(self.modalities or set())


@dataclass
class Rejection:
    model_id: Any
    name: str = ""
    reasons: list = field(default_factory=list)


@dataclass
class EligibilityRequirements:
    required_capabilities: Sequence[str] = ()
    required_modalities: Sequence[str] = ()
    min_context: int = 0
    need_tools: bool = False
    need_streaming: bool = False
    need_structured: bool = False
    budget: float | None = None
    hard_budget: bool = False
    allowed_model_ids: Iterable[Any] | None = None
    allowed_providers: Iterable[Any] | None = None
    allow_statuses: Sequence[str] = ("active", "experimental", "degraded")
    # router-style extras
    needed_tokens: int = 2000
    output_tokens: int = 768
    user_tier: Any = None
    mode: Any = None
    manual_mode: bool = False
    reject_unknown_pricing_under_budget: bool = True
    reason_style: str = "profile"  # profile | router
    unknown_pricing_reason: str | None = None
    # tier gating kept optional
    min_tier: Any = None


def _requirements_from(requirements: Any, **kwargs: Any) -> EligibilityRequirements:
    if isinstance(requirements, EligibilityRequirements):
        base = requirements
    elif isinstance(requirements, Mapping):
        base = EligibilityRequirements(**{k: v for k, v in requirements.items() if k in EligibilityRequirements.__dataclass_fields__})
    else:
        base = EligibilityRequirements()
        if requirements is not None:
            for name in EligibilityRequirements.__dataclass_fields__:
                if hasattr(requirements, name):
                    setattr(base, name, getattr(requirements, name))
    # apply kwargs
    for key, value in kwargs.items():
        if key in EligibilityRequirements.__dataclass_fields__:
            setattr(base, key, value)
    if base.unknown_pricing_reason is None:
        if base.reason_style == "router":
            base.unknown_pricing_reason = "unknown pricing with budget limit"
        else:
            base.unknown_pricing_reason = "unknown pricing with hard budget"
    return base


def normalize_from_profile(profile: Any, history_entry: Any = None, load_snap: Any = None, task_domain: Any = None) -> CandidateEvidence:
    try:
        from .model_profile import ModelProfile  # noqa: F401
    except Exception:
        pass
    history = history_entry if isinstance(history_entry, Mapping) else {}
    if load_snap is None:
        extra = getattr(profile, "extra", None)
        if isinstance(extra, Mapping):
            load_snap = extra.get("system_load")
    # quality / task_fit
    try:
        q = quality_unit(profile)
    except Exception:
        q = None
    if task_domain:
        try:
            tf = task_fit_unit(profile, task_domain)
        except Exception:
            tf = q
    else:
        tf = q
    # Task-fit provenance parity (FD): when domain-specific benchmark
    # evidence exists it IS the quality evidence both adapters see (the
    # candidate adapter's bench is the category/domain bench).
    if tf is not None:
        q = tf
    # reliability
    rel_tuple = reliability_unit(history) if isinstance(history, Mapping) else (None, [])
    rel = rel_tuple[0] if isinstance(rel_tuple, tuple) else rel_tuple
    # RU-06 unification: latency evidence preference is avg first (the
    # dispatch observed-stats source), then p95 (feedback history source) —
    # ONE canonical order for both adapters.
    lat = None
    if isinstance(history, Mapping):
        lat = _to_float(history.get("avg_latency_ms"))
        if lat is None:
            lat = latency_value(history)
    e2e = end_to_end_latency_ms(history) if isinstance(history, Mapping) else None
    # availability not computed here (scoring)
    extra = getattr(profile, "extra", None)
    provider_enabled = True
    if isinstance(extra, Mapping):
        if "provider_enabled" in extra:
            provider_enabled = bool(extra.get("provider_enabled"))
    pricing_known = getattr(profile, "input_cost", None) is not None and getattr(profile, "output_cost", None) is not None
    capabilities = set(getattr(profile, "capabilities", set()) or set())
    # RU-13 unification: canonicalize capability aliases on the profile side
    # exactly as the candidate side does ("code" -> "coding").
    try:
        capabilities = {canonical_capability(c) for c in capabilities}
    except Exception:
        pass
    modalities = set(getattr(profile, "modalities", set()) or set())
    status = getattr(profile, "status", "")
    ev = CandidateEvidence(
        model_id=str(getattr(profile, "model_id", "")),
        model_id_int=getattr(profile, "model_id", None),
        name=getattr(profile, "name", ""),
        provider_id=getattr(profile, "provider_id", None),
        provider_name=getattr(profile, "provider_name", ""),
        status=status,
        enabled=bool(getattr(profile, "enabled", True)),
        provider_enabled=provider_enabled,
        healthy=bool(getattr(profile, "healthy", True)),
        capabilities=capabilities,
        modalities=modalities,
        context_window=getattr(profile, "context_window", None),
        supports_tools=getattr(profile, "supports_tools", None),
        supports_streaming=getattr(profile, "supports_streaming", None),
        supports_structured=getattr(profile, "supports_structured", None),
        pricing_known=pricing_known,
        input_cost_per_1m=getattr(profile, "input_cost", None),
        output_cost_per_1m=getattr(profile, "output_cost", None),
        cost_per_task=None,
        quality=q,
        task_fit=tf,
        reliability=rel,
        latency_ms=lat,
        end_to_end_latency_ms=e2e,
        observed_n=observed_n(history) if isinstance(history, Mapping) else 0.0,
        load=load_snap,
        is_mock=bool((extra or {}).get("is_mock", False)) if isinstance(extra, Mapping) else False,
    )
    ev._profile = profile
    return ev


def _price_from_candidate(data: Mapping[str, Any], which: str) -> float | None:
    # which: input/output
    # million / 1m keys
    for key, value in data.items():
        lk = str(key).lower()
        if which not in lk:
            continue
        if "million" in lk or "1m" in lk:
            v = _to_float(value)
            if v is not None:
                return v
    # 1k keys
    for key, value in data.items():
        lk = str(key).lower()
        if which not in lk:
            continue
        if "1k" in lk:
            v = _to_float(value)
            if v is not None:
                return v * 1000.0
    # bare price/cost keys
    bare_candidates = [f"{which}_price", f"{which}_cost", f"{which}_cost_per_task"]
    for key in bare_candidates:
        if key in data:
            v = _to_float(data.get(key))
            if v is not None:
                return v  # treated as per-1m (RU-21)
    # generic cost/cost_per_task
    if which == "input":
        v = _to_float(data.get("cost_per_task") or data.get("cost"))
        if v is not None:
            return v
    return None


def normalize_from_candidate(norm_dict: Any, task_domain: Any = None) -> CandidateEvidence:
    data = norm_dict if isinstance(norm_dict, Mapping) else {}
    # provider
    provider = data.get("provider")
    if not isinstance(provider, Mapping):
        provider = {}
    provider_enabled = provider.get("enabled", True)
    if "provider_enabled" in data:
        provider_enabled = data.get("provider_enabled", provider_enabled)
    healthy = data.get("healthy")
    if healthy is None:
        healthy = data.get("is_healthy", data.get("provider_healthy", provider.get("healthy", True)))
    # capabilities
    caps_raw = data.get("capabilities", data.get("capability", []))
    if caps_raw is None:
        caps_raw = []
    if isinstance(caps_raw, str):
        caps_raw = [caps_raw]
    capabilities = {canonical_capability(x) for x in (caps_raw or [])}
    # modalities
    mods_raw = data.get("modalities", [])
    if isinstance(mods_raw, str):
        mods_raw = [mods_raw]
    modalities = set(mods_raw or [])
    # context
    ctx = data.get("context_window", data.get("context"))
    # pricing
    input_price = _price_from_candidate(data, "input")
    output_price = _price_from_candidate(data, "output")
    pricing_known = data.get("pricing_known")
    if pricing_known is None:
        pricing_known = (input_price is not None and output_price is not None) or data.get("cost_per_task") is not None or data.get("cost") is not None
    # quality
    bench = data.get("bench")
    if bench is None:
        bench = data.get("bench_score")
    if bench is None:
        benchmarks = data.get("benchmarks")
        if not isinstance(benchmarks, Mapping):
            raw = data.get("raw")
            if isinstance(raw, Mapping):
                benchmarks = raw.get("benchmarks")
        if isinstance(benchmarks, Mapping) and benchmarks:
            vals = [_to_float(v) for v in benchmarks.values()]
            vals = [v for v in vals if v is not None]
            bench = (sum(vals) / len(vals)) if vals else None
    quality = _to_float(bench)
    if quality is not None:
        quality = _clamp01(quality)
    task_fit = quality
    # reliability
    reliability = _to_float(data.get("success_rate", data.get("reliability")))
    if reliability is not None:
        reliability = _clamp01(reliability)
    # latency
    latency = _to_float(data.get("latency_ms", data.get("latency")))
    # end-to-end (seconds -> ms) if present (also in raw producer dict)
    e2e = None
    _raw_map = data.get("raw") if isinstance(data.get("raw"), Mapping) else {}
    for key in ("expected_end_to_end_latency_s", "end_to_end_latency_s"):
        v = _to_float(data.get(key))
        if v is None and isinstance(_raw_map, Mapping):
            v = _to_float(_raw_map.get(key))
        if v is not None:
            e2e = max(0.0, v) * 1000.0
            break
    # Manufactured-latency guard: router normalization defaults latency to
    # 1000ms when the producer supplied none.  If the RAW producer dict has
    # no latency evidence at all, canonical latency stays unknown (None) so
    # the FASTEST no-evidence guard can engage identically on both adapters.
    if isinstance(_raw_map, Mapping) and _raw_map is not None and len(_raw_map) > 0:
        _lat_keys = ("latency_ms", "avg_latency_ms", "p50_latency_ms", "latency", "avg_latency_s",
                     "expected_end_to_end_latency_s", "end_to_end_latency_s")
        if not any(k in _raw_map for k in _lat_keys) and "latency_ms" in data:
            latency = None
    # observed n
    observed_n_val = _to_float(data.get("n_samples", data.get("observed_n", 0))) or 0.0
    # status
    status = data.get("status", "")
    # capabilities declared flag
    capabilities_declared = "capabilities" in data or "capability" in data
    bench_unmeasured = bool(data.get("bench_unmeasured", False))
    if bench is None and "bench_score" not in data:
        bench_unmeasured = True
    # model id
    model_id = str(data.get("model_id", data.get("id", data.get("name", ""))))
    model_id_int = None
    try:
        model_id_int = int(model_id)
    except (TypeError, ValueError):
        # Dispatch candidates are name-keyed ("benchking") with the numeric
        # registry id under "id"/raw["id"] — recover it so id-keyed evidence
        # (feedback history, affinity, load snapshots) joins correctly.
        for _alt in (data.get("_model_db_id"), data.get("id"), (data.get("raw") or {}).get("id") if isinstance(data.get("raw"), Mapping) else None, (data.get("raw") or {}).get("_model_db_id") if isinstance(data.get("raw"), Mapping) else None):
            try:
                model_id_int = int(_alt)  # type: ignore[arg-type]
                break
            except (TypeError, ValueError):
                continue
    # context window normalize 0 -> None for unknown? router uses 0; canonical treats 0 as unknown
    if ctx == 0:
        ctx = None
    ev = CandidateEvidence(
        model_id=model_id,
        model_id_int=model_id_int,
        name=data.get("name", model_id),
        provider_id=provider.get("id", data.get("provider_id")),
        provider_name=provider.get("name", data.get("provider_name", "")),
        status=status,
        enabled=bool(data.get("enabled", True)),
        provider_enabled=bool(provider_enabled),
        healthy=bool(healthy),
        capabilities=capabilities,
        modalities=modalities,
        context_window=ctx,
        supports_tools=data.get("supports_tools", None),
        supports_streaming=data.get("supports_streaming", None),
        supports_structured=data.get("supports_structured", None),
        pricing_known=bool(pricing_known),
        input_cost_per_1m=input_price,
        output_cost_per_1m=output_price,
        cost_per_task=data.get("cost_per_task", data.get("cost")),
        quality=quality,
        task_fit=task_fit,
        reliability=reliability,
        latency_ms=latency,
        end_to_end_latency_ms=e2e,
        observed_n=observed_n_val,
        load=data.get("system_load", data.get("load")),
        is_mock=bool(data.get("is_mock", data.get("mock", False))),
        bench_unmeasured=bench_unmeasured,
    )
    ev._candidate = norm_dict
    # store declared flag in a side channel via assumptions? Keep on candidate ref.
    ev._capabilities_declared = capabilities_declared
    return ev


# --------------------------------------------------------------------------- #
# Eligibility
# --------------------------------------------------------------------------- #


def _provider_matches(profile_provider_id: Any, profile_provider_name: Any, allowed: Iterable[Any]) -> bool:
    for value in allowed:
        if isinstance(value, int) and not isinstance(value, bool):
            if profile_provider_id == value:
                return True
        else:
            text = str(value).strip()
            if text == str(profile_provider_name) or text == str(profile_provider_id):
                return True
    return False


def canonical_eligibility(evidence_list: Iterable[CandidateEvidence], requirements: Any = None, **kwargs: Any) -> tuple[list[CandidateEvidence], list[Rejection]]:
    req = _requirements_from(requirements, **kwargs)
    permitted_statuses = {str(s).lower() for s in (req.allow_statuses or [])}
    allowed_ids = set(req.allowed_model_ids) if req.allowed_model_ids is not None else None
    allowed_providers = set(req.allowed_providers) if req.allowed_providers is not None else None

    eligible: list[CandidateEvidence] = []
    rejected: list[Rejection] = []

    for ev in evidence_list:
        reasons: list[str] = []
        style = req.reason_style

        if not ev.enabled:
            reasons.append("model disabled")
        if ev.provider_enabled is False:
            reasons.append("provider disabled")
        elif not ev.healthy:
            reasons.append("provider unhealthy")

        status = str(ev.status).lower()
        if status == "":
            status = "active"
        if status not in permitted_statuses:
            if status == "deprecated":
                reasons.append("status deprecated")
            elif status == "disabled":
                reasons.append("status disabled")
            elif style == "router":
                # router treats discovered as a status string
                reasons.append(f"status {status} not allowed")
            else:
                if status == "discovered":
                    reasons.append("status discovered not allowed")
                else:
                    reasons.append(f"status {status} not allowed")

        if allowed_ids is not None:
            # model id matching: try int and str
            mid = ev.model_id_int if ev.model_id_int is not None else ev.model_id
            if mid not in allowed_ids and str(ev.model_id) not in {str(x) for x in allowed_ids}:
                reasons.append("model not allowed")

        if allowed_providers is not None:
            matched = False
            for value in allowed_providers:
                if isinstance(value, int) and not isinstance(value, bool):
                    if ev.provider_id == value:
                        matched = True
                        break
                else:
                    text = str(value).strip()
                    if text == ev.provider_name or text == str(ev.provider_id):
                        matched = True
                        break
            if not matched:
                reasons.append("provider not allowed")

        # capabilities — canonicalize BOTH sides (RU-13): adapters may supply
        # raw ("coding") or canonical ("code") forms; satisfaction must not
        # depend on which adapter built the evidence.
        required_caps = [canonical_capability(c) for c in (req.required_capabilities or [])]
        if ev.capabilities:
            ev.capabilities = {canonical_capability(c) for c in ev.capabilities}
        # router style: skip if not declared
        declared = getattr(ev, "_capabilities_declared", True)
        if style == "router" and not declared:
            # undeclared -> router historically skips; canonical treats undeclared as missing (RU-12)
            pass
        for capability in required_caps:
            if not capability_satisfied(capability, ev.capabilities):
                reasons.append(f"missing capability: {capability}")

        for modality in (req.required_modalities or []):
            if modality not in ev.modalities:
                reasons.append(f"missing modality: {modality}")

        if req.min_context:
            context = ev.context_window
            if context is None or context < req.min_context:
                if style == "router":
                    reasons.append(_context_reason("router", context if context else 0, req.min_context) if False else f"context window {context if context else 0} < {req.min_context} tokens needed")
                else:
                    reasons.append(
                        "context window "
                        + (_fmt_tokens(context) if context is not None else "unknown")
                        + f" < required {_fmt_tokens(req.min_context)}"
                    )

        if req.need_tools:
            if ev.supports_tools is False:
                reasons.append("tools required" if style == "profile" else "no tool support")
            elif ev.supports_tools is None:
                if style == "router":
                    if not ({"tools", "function_calling"} & {canonical_capability(c) for c in ev.capabilities}):
                        reasons.append("tool support not declared")
                else:
                    # profile style: supports_tools None counts as not supported only if required
                    reasons.append("tools required")
        if req.need_streaming:
            if ev.supports_streaming is not True:
                reasons.append("streaming required")
        if req.need_structured:
            if ev.supports_structured is not True:
                reasons.append("structured output required")

        # tier gating (router style)
        if req.user_tier is not None and style == "router":
            try:
                from .router import TIER_LEVEL, MODE_MIN_TIER, EntitlementTier, enum_value, ExecutionMode
            except Exception:
                from router import TIER_LEVEL, MODE_MIN_TIER, EntitlementTier, enum_value, ExecutionMode  # type: ignore
            try:
                required_tier = enum_value(MODE_MIN_TIER.get(getattr(req.mode, "value", str(req.mode)), "BASIC"), EntitlementTier, EntitlementTier.BASIC)
                if TIER_LEVEL[req.user_tier.value] < TIER_LEVEL[required_tier.value]:
                    reasons.append(f"entitlement {req.user_tier.value} does not allow mode {req.mode.value}")
                if TIER_LEVEL[req.user_tier.value] < TIER_LEVEL.get(getattr(ev, "min_tier", "BASIC") if False else "BASIC", 0):
                    pass
            except Exception:
                pass

        # budget
        tokens_in = req.needed_tokens if style == "router" else 2000
        tokens_out = req.output_tokens if style == "router" else 800
        if style == "profile":
            tokens_in = 2000
            tokens_out = 800
        if ev.cost_per_task is not None:
            cost_est = ev.cost_per_task
        elif ev.pricing_known and ev.input_cost_per_1m is not None and ev.output_cost_per_1m is not None:
            cost_est = (tokens_in / 1_000_000 * float(ev.input_cost_per_1m) + tokens_out / 1_000_000 * float(ev.output_cost_per_1m))
        else:
            cost_est = None

        budget = req.budget
        hard_budget = req.hard_budget or (style == "router" and budget is not None)
        # manual bypasses pricing-unknown + saturated load
        if req.manual_mode:
            hard_budget = False
            # pricing unknown does not block manual
            budget_for_unknown = False
        else:
            budget_for_unknown = True

        if budget is not None or hard_budget:
            if cost_est is None:
                if hard_budget and budget_for_unknown:
                    reasons.append(req.unknown_pricing_reason or "unknown pricing with hard budget")
                elif style == "router" and budget is not None and budget_for_unknown:
                    reasons.append(req.unknown_pricing_reason or "unknown pricing with budget limit")
                elif style == "profile" and req.hard_budget:
                    reasons.append("unknown pricing with hard budget")
                # soft profile path: flag assumption handled by caller
            elif budget is not None and float(budget) < cost_est:
                if style == "profile":
                    reasons.append(f"budget {_fmt_usd(float(budget))} < estimated minimum {_fmt_usd(cost_est)}")
                else:
                    reasons.append(f"cost ${cost_est:.6f} exceeds budget ${float(budget):.6f}")

        # load snapshot
        load = ev.load
        if isinstance(load, Mapping):
            quota = load.get("quota_remaining")
            if load.get("rate_limited") is True or (isinstance(quota, (int, float)) and not isinstance(quota, bool) and quota <= 0):
                reasons.append("rate limited / quota exhausted" if style == "profile" else "rate limited / quota exhausted")
            circuit = str(load.get("circuit_state") or "").strip().lower()
            if circuit == "open":
                reasons.append("provider circuit open (real-time load)" if style == "profile" else "provider circuit open")
            saturated = load.get("saturated") is True
            if saturated and not req.manual_mode:
                if style == "profile":
                    reasons.append(
                        "model saturated (real-time load): "
                        f"{load.get('in_flight')} in flight, "
                        f"{load.get('provider_in_flight')} provider-wide, "
                        f"{load.get('recent_rpm')} recent rpm"
                    )
                else:
                    # router doesn't hard-reject saturated by default historically; canonical rejects for automatic
                    reasons.append("model saturated (real-time load)")

        if reasons:
            rejected.append(Rejection(model_id=ev.model_id_int if ev.model_id_int is not None else ev.model_id, name=ev.name, reasons=reasons))
        else:
            eligible.append(ev)

    return eligible, rejected


def _fmt_usd(value: float) -> str:
    return f"{value:g}"


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #


def _availability_for(ev: CandidateEvidence) -> float:
    status_factor = _status_availability(ev.status)
    enabled_factor = 1.0 if ev.enabled else 0.0
    healthy_factor = 1.0 if ev.healthy else 0.0
    base = status_factor * (0.4 * enabled_factor + 0.6 * healthy_factor)
    ls = _load_score(ev.load)
    if ls is not None:
        base *= 0.3 + 0.7 * ls
    return _clamp01(base)


def canonical_scoring(
    evidence_list: Iterable[CandidateEvidence],
    *,
    policy: Any = "BALANCED",
    budget: float | None = None,
    weights_override: Mapping[str, Any] | None = None,
    input_tokens: int = 2000,
    output_tokens: int = 800,
    task_profile: Any = None,
    complexity: Any = None,
    validation: Any = None,
    profile_quality_threshold: float | None = None,
    manual: bool = False,
    quality_history: Mapping[Any, Any] | None = None,
    user_affinity: Mapping[Any, Any] | None = None,
) -> list[CandidateEvidence]:
    # Historical feedback (P1): feedback.quality_history per model id and
    # feedback.user_affinity per model id.  Keyed lookups accept int or str ids.
    _qh: dict[str, Any] = {}
    if isinstance(quality_history, Mapping):
        for _k, _v in quality_history.items():
            if isinstance(_v, Mapping):
                _qh[str(_k)] = _v
    _ua: dict[str, float] = {}
    if isinstance(user_affinity, Mapping):
        for _k, _v in user_affinity.items():
            _fv = _to_float(_v.get("affinity") if isinstance(_v, Mapping) else _v)
            if _fv is not None:
                # Bound enforced IN the scorer (not producer-side only):
                # affinity is a 0..1 mean by construction.
                _ua[str(_k)] = _clamp01(_fv)
    # policy canonical
    policy_str = str(policy).strip().upper() if not hasattr(policy, "value") else str(policy.value).strip().upper()
    # map legacy profile names? Keep as is; _POLICY_ALIASES lower
    canonical_policy = _POLICY_ALIASES.get(str(policy).strip().lower() if not hasattr(policy, "value") else str(policy.value).strip().lower(), "BALANCED")
    # if policy is a profile name
    profile_map = {"ECONOMY": "MAX_EFFICIENCY", "QUALITY": "MAX_QUALITY", "SPEED": "FASTEST", "BALANCED": "BALANCED"}
    if canonical_policy == "BALANCED" and str(policy_str) in profile_map:
        canonical_policy = profile_map[policy_str]

    weights = _resolve_weights(weights_override)
    # merge default weights with canonical consolidated defaults
    base_defaults = default_weights()
    for name in FACTORS:
        # prefer explicit env-consolidated defaults when no override
        if weights_override is None or name not in (weights_override or {}):
            weights[name] = base_defaults.get(name, weights.get(name, 0.0))
    # Actually _resolve_weights already starts from default_weights (ranking's). Replace with consolidated:
    weights = default_weights()
    if weights_override:
        for name, raw in weights_override.items():
            if name not in FACTORS:
                continue
            value = _to_float(raw)
            if value is not None and value >= 0:
                weights[name] = value

    policy_weights, canonical_policy = _policy_adjustments(canonical_policy, weights)
    auto_notes: list[str] = []
    if str(canonical_policy) == "BALANCED" and str(policy).strip().lower() in ("auto", "automatic"):
        adaptive_source = task_profile
        if complexity is not None or validation is not None:
            adaptive_source = {
                "complexity": complexity if complexity is not None else None,
                "validation": validation if validation is not None else None,
            }
        policy_weights, auto_notes = _auto_adapt_weights(policy_weights, adaptive_source)

    evidences = list(evidence_list)
    per_item: list[dict[str, Any]] = []

    for ev in evidences:
        assumptions: list[str] = list(ev.assumptions or [])
        # retry
        prob = ev.reliability
        if prob is None:
            retry = 1.0
            assumptions.append("no success history: retry factor assumed 1.0")
        else:
            retry = min(3.0, 1.0 / max(prob, 0.35))
        # cost
        if ev.cost_per_task is not None:
            cost = ev.cost_per_task
            assumptions = assumptions
        elif ev.pricing_known and ev.input_cost_per_1m is not None and ev.output_cost_per_1m is not None:
            in_cost = float(ev.input_cost_per_1m)
            out_cost = float(ev.output_cost_per_1m)
            cost = (input_tokens / 1_000_000 * in_cost + output_tokens / 1_000_000 * out_cost) * retry
            cost = max(0.0, cost)
        else:
            cost = None
            assumptions.append("pricing incomplete: cost component excluded")
        # quality / task_fit
        quality = ev.quality
        if quality is not None:
            quality = _clamp01(quality)
        task_fit = ev.task_fit
        if task_fit is None:
            task_fit = quality
        if task_fit is not None:
            task_fit = _clamp01(task_fit)
        if quality is None:
            assumptions.append("no benchmark evidence: quality excluded")
        if task_fit is None:
            assumptions.append("no benchmark evidence: task_fit excluded")
        # P1 feedback learning: blend historical output-quality evidence into
        # the quality component, confidence-weighted (max 60% weight).  This
        # NEVER touches reliability (provider/execution success stays in the
        # reliability component via observed stats).
        _hist = _qh.get(str(ev.model_id))
        if _hist is None and ev.model_id_int is not None:
            _hist = _qh.get(str(ev.model_id_int))
        hist_score: float | None = None
        hist_conf = 0.0
        if isinstance(_hist, Mapping):
            _raw = _to_float(_hist.get("raw_score"))
            if _raw is not None:
                hist_score = _clamp01(_raw)
                hist_conf = _clamp01(_to_float(_hist.get("confidence")) or 0.0)
                _w = 0.6 * hist_conf
                if quality is not None:
                    quality = _clamp01((1.0 - _w) * quality + _w * hist_score)
                else:
                    # FD-6: with NO benchmark evidence, sparse history must not
                    # masquerade as a measured top score.  Use the already
                    # shrinkage-adjusted quality_score (prior-blended); when a
                    # producer only supplied raw+confidence, invert the
                    # confidence formula (conf = w/(w+3)) and shrink manually.
                    _shrunk = _to_float(_hist.get("quality_score"))
                    if _shrunk is None:
                        _w_eq = (3.0 * hist_conf / (1.0 - hist_conf)) if hist_conf < 1.0 else 30.0
                        _shrunk = (_w_eq * hist_score + 2.0 * 0.55) / (_w_eq + 2.0)
                    quality = _clamp01(_shrunk)
                assumptions.append(
                    f"historical quality feedback blended (score {hist_score:.3f}, "
                    f"confidence {hist_conf:.3f}, weight {_w:.3f})"
                )
        _aff = _ua.get(str(ev.model_id))
        if _aff is None and ev.model_id_int is not None:
            _aff = _ua.get(str(ev.model_id_int))
        reliability = ev.reliability
        if reliability is not None:
            reliability = _clamp01(reliability)
        # latency
        latency = ev.latency_ms
        if canonical_policy == "FASTEST" and ev.end_to_end_latency_ms is not None:
            latency = ev.end_to_end_latency_ms
            assumptions.append("FASTEST uses expected_end_to_end_latency_s from model history")
        load_score = _load_score(ev.load)
        inflation = load_latency_inflation(load_score)
        if load_score is not None and latency is not None and inflation > 1.0:
            latency = latency * inflation
            assumptions.append(f"real-time load {load_score:.3f}: latency inflated x{inflation:.2f} for queueing")
        # availability
        availability = _availability_for(ev)
        # confidence
        conf = confidence_value({"n": ev.observed_n, "confidence": None}) if ev.observed_n else 0.0
        if ev.observed_n:
            conf = _clamp01(min(1.0, max(0.0, ev.observed_n) / 30.0))
        else:
            conf = 0.0
        # units
        units = {
            "quality": quality,
            "task_fit": task_fit,
            "cost": None,
            "speed": None,
            "reliability": reliability,
            "availability": availability,
        }
        per_item.append({
            "ev": ev,
            "assumptions": assumptions,
            "cost": cost,
            "latency": latency,
            "units": units,
            "confidence": conf,
            "load_score": load_score,
            "load_inflation": inflation,
            "quality": quality,
            "task_fit": task_fit,
            "reliability": reliability,
            "quality_history_score": hist_score,
            "quality_history_confidence": hist_conf,
            "user_affinity": _aff,
            "availability": availability,
        })

    known_costs = [item["cost"] for item in per_item if item["cost"] is not None]
    known_latencies = [item["latency"] for item in per_item if item["latency"] is not None]
    for item in per_item:
        units = item["units"]
        units["cost"] = cost_unit(item["cost"], known_costs, budget)
        units["speed"] = speed_unit(item["latency"], known_latencies)
        if units["speed"] is None:
            item["assumptions"].append("no p95 latency history: speed component excluded")
        missing = sum(1 for name in FACTORS if units[name] is None)
        missing_ratio = missing / len(FACTORS)
        penalty = calibrated_uncertainty_penalty(missing_ratio, item["confidence"], item["ev"].observed_n)
        item["missing_ratio"] = missing_ratio
        item["penalty"] = penalty
        item["missing"] = missing

    # dedupe + normalize + score
    for item in per_item:
        units = item["units"]
        deduped, dedupe_adjusted = _dedupe_weights(units, policy_weights)
        calibrated = normalize_weights(deduped)
        weighted = 0.0
        denominator = 0.0
        for name in FACTORS:
            unit = units[name]
            if unit is None:
                continue
            weight = calibrated[name]
            weighted += weight * unit
            denominator += weight
        base = weighted / denominator if denominator > 0 else 0.0
        score = _clamp01(base + penalty)
        ls = item["load_score"]
        if ls is not None:
            multiplier = 0.6 + 0.4 * float(ls)
            score = _clamp01(score * multiplier)
            item["assumptions"].append(f"real-time load score {float(ls):.3f} applied (x{multiplier:.3f})")
        # RU-23: a candidate with essentially no evidence (only availability
        # known) must not score near the top on renormalized availability
        # alone — cap its score so measured peers always outrank it.
        if item.get("missing_ratio", 0.0) >= 0.8:
            score = _clamp01(score * 0.5)
            item["assumptions"].append("no-evidence candidate: score capped (missing >=80% of factors)")
        _aff_v = item.get("user_affinity")
        if _aff_v is not None:
            # P1: the requesting user's own historical affinity — a small,
            # bounded nudge (±5%), never enough to override hard evidence.
            _am = 1.0 + 0.10 * (float(_aff_v) - 0.5)
            score = _clamp01(score * _am)
            item["assumptions"].append(f"user affinity {float(_aff_v):.3f} applied (x{_am:.3f})")
        item["score"] = score
        item["base"] = base
        item["calibrated"] = calibrated
        item["dedupe_adjusted"] = dedupe_adjusted
        if dedupe_adjusted:
            item["assumptions"].append("task_fit equals quality benchmark: fit weight halved (dedupe_adjusted)")

    # attach to evidences
    for item in per_item:
        ev = item["ev"]
        units = item["units"]
        ev.score = item["score"]
        ev.expected_cost = item["cost"]
        ev.expected_latency_ms = item["latency"]
        ev.confidence = item["confidence"]
        ev.assumptions = list(item["assumptions"])
        ev.eligible = True
        ev.components = {
            **{name: units[name] for name in FACTORS},
            "weights": dict(policy_weights),
            **{f"weight_{name}": float(policy_weights[name]) for name in FACTORS},
            "normalized_weights": dict(item["calibrated"]),
            **{f"normalized_weight_{name}": float(item["calibrated"][name]) for name in FACTORS},
            "dedupe_adjusted": bool(item["dedupe_adjusted"]),
            "load_score": item["load_score"],
            "load_in_flight": (ev.load or {}).get("in_flight") if isinstance(ev.load, Mapping) else None,
            "load_queued": (ev.load or {}).get("queued") if isinstance(ev.load, Mapping) else None,
            "load_recent_rpm": (ev.load or {}).get("recent_rpm") if isinstance(ev.load, Mapping) else None,
            "load_saturated": (ev.load or {}).get("saturated") if isinstance(ev.load, Mapping) else None,
            "load_latency_inflation": item["load_inflation"],
            "quality_history_score": item.get("quality_history_score"),
            "quality_history_confidence": item.get("quality_history_confidence"),
            "user_affinity": item.get("user_affinity"),
            "missing_component_ratio": item["missing_ratio"],
            "uncertainty_penalty": item["penalty"],
            "penalty": item["penalty"],
            "base_score": item["base"],
            "confidence_kind": "heuristic",
            "calibration_note": _calibration_note({"dedupe_adjusted": item["dedupe_adjusted"]}, auto_notes),
        }
        ev.history_status = getattr(ev, "history_status", "")

    # ordering
    if canonical_policy == "MAX_QUALITY":
        def _mq_key(item):
            ev = item["ev"]
            q = item["quality"]
            r = item["reliability"]
            qv = float(q) if isinstance(q, (int, float)) else 0.0
            rv = float(r) if isinstance(r, (int, float)) else qv
            qc = 0.571 * qv + 0.429 * rv
            ls = item["load_score"] if item["load_score"] is not None else 1.0
            return (
                -qc,
                -rv,
                item["cost"] if item["cost"] is not None else float("inf"),
                -ls,
                ev.model_id,
            )
        per_item.sort(key=_mq_key)
    elif canonical_policy == "FASTEST":
        if any(item["latency"] is not None for item in per_item):
            per_item.sort(key=lambda item: (
                item["latency"] if item["latency"] is not None else float("inf"),
                -(item["load_score"] if item["load_score"] is not None else 1.0),
                item["cost"] if item["cost"] is not None else float("inf"),
                item["ev"].model_id,
            ))
        else:
            for item in per_item:
                item["assumptions"].append("FASTEST: latency unmeasured for all candidates — ordering by score, not speed")
            # keep score order (already by score desc? need sort)
            per_item.sort(key=lambda item: (-item["score"], item["ev"].model_id))
    elif canonical_policy == "MAX_EFFICIENCY":
        floor = max(efficiency_quality_threshold(), profile_quality_threshold or 0.0)
        qualified = [item for item in per_item if (item["quality"] if item["quality"] is not None else 0.0) >= floor]
        if not qualified and per_item:
            # kept-best fallback: highest score — ONLY when the best has
            # actual quality evidence.  A candidate with unknown quality
            # must not pass the floor as "kept best" (RU-23).
            best = max(per_item, key=lambda x: (x["score"], ))
            if best["quality"] is not None:
                best["assumptions"].append(f"quality threshold {floor:g} excluded all candidates: kept highest-scoring model")
                qualified = [best]
        qualified.sort(key=lambda item: (
            item["cost"] if item["cost"] is not None else float("inf"),
            -(item["quality"] if item["quality"] is not None else 0.0),
            -(item["load_score"] if item["load_score"] is not None else 1.0),
            item["latency"] if item["latency"] is not None else float("inf"),
            item["ev"].model_id,
        ))
        for item in qualified:
            item["assumptions"].append(f"MAX_EFFICIENCY quality threshold {floor:g} applied")
        per_item = qualified
    else:
        # BALANCED / AUTOMATIC / MANUAL-alias: by score desc
        per_item.sort(key=lambda item: (-item["score"], item["ev"].model_id))

    # update assumptions on ev for any ordering notes added
    for item in per_item:
        item["ev"].assumptions = list(item["assumptions"])

    return [item["ev"] for item in per_item]


def manual_eligibility(ev: CandidateEvidence, requirements: Any = None, **kwargs: Any) -> tuple[bool, list[str]]:
    req = _requirements_from(requirements, manual_mode=True, **kwargs)
    # bypass load saturation, unknown pricing, quality floor by manual_mode already
    elig, rej = canonical_eligibility([ev], req)
    if elig:
        return True, []
    reasons = rej[0].reasons if rej else []
    return False, reasons


def decide_manual(evidence_list: Iterable[CandidateEvidence], chosen_id: Any, requirements: Any = None, **kwargs: Any) -> CandidateEvidence:
    req = _requirements_from(requirements, manual_mode=True, **kwargs)
    # hard filters except load/pricing
    elig, rej = canonical_eligibility(list(evidence_list), req)
    # chosen must be in elig by id
    matches = [ev for ev in elig if str(ev.model_id) == str(chosen_id) or (ev.model_id_int is not None and str(ev.model_id_int) == str(chosen_id))]
    if not matches:
        # find existing
        existing = [ev for ev in evidence_list if str(ev.model_id) == str(chosen_id) or (ev.model_id_int is not None and str(ev.model_id_int) == str(chosen_id))]
        if existing:
            elig2, rej2 = canonical_eligibility([existing[0]], _requirements_from(req, manual_mode=False))
            reasons = rej2[0].reasons if rej2 else ["manual model failed validation"]
        else:
            reasons = ["manual model not found among evaluated candidates"]
        raise ValueError("; ".join(reasons))
    return matches[0]


canonical_decide_manual = decide_manual