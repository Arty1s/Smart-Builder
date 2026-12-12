"""Cheap analysis-model bootstrap policy (Phase 2, T1).

Picks a CHEAP model for task-classification calls independently of final
routing.  The analysis model is selected by an explicit, auditable policy:

1. ``ANALYSIS_MODEL_ID`` environment variable wins when set (operator pin).
2. Otherwise the enabled provider model with the lowest input price
   (``model_pricing.input_cost_per_1m``) from the database wins.
3. Otherwise there is no analysis model (``None``) and callers must stay
   fully deterministic.

The selected model is used ONLY for classification metadata (domains,
complexity, capabilities, requirements, ambiguity flags, implicit
requirements).  It never selects the final execution model.

Budget: every analysis call is capped at ``ANALYSIS_BUDGET_USD``
(default 0.002 USD).  Calls are issued with temperature 0, at most
``ANALYSIS_MAX_TOKENS`` output tokens, and a JSON-mode system prompt that
asks ONLY for structured classification fields.

This module must never import the router (verified by tests, statically via
AST and at runtime in a fresh interpreter).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Callable, Mapping

try:  # package import (normal application path)
    from .task_profile import TaskDomain
except ImportError:  # direct-file import in unit tests
    from task_profile import TaskDomain  # type: ignore

ANALYSIS_MODEL_ID_ENV_VAR = "ANALYSIS_MODEL_ID"
ANALYSIS_BUDGET_ENV_VAR = "ANALYSIS_BUDGET_USD"

#: Hard cap on classification output tokens per call.
ANALYSIS_MAX_TOKENS = 400
#: Deterministic classification output.
ANALYSIS_TEMPERATURE = 0.0
#: Default per-call spend cap in USD (overridable via ``ANALYSIS_BUDGET_USD``).
DEFAULT_ANALYSIS_BUDGET_USD = 0.002

_ALLOWED_DOMAINS = sorted(d.value for d in TaskDomain)

#: JSON-mode system prompt: asks ONLY for structured classification fields.
#: The model must return a single JSON object and nothing else.
ANALYSIS_SYSTEM_PROMPT = (
    "You are a task classifier. Respond with a single JSON object and "
    "absolutely nothing else (no prose, no markdown fences).\n"
    "Only the following fields are allowed; every field is optional:\n"
    "{\n"
    '  "primary_domain": "<one of: ' + ", ".join(_ALLOWED_DOMAINS) + '>",\n'
    '  "secondary_domains": ["<domain>", ...],\n'
    '  "complexity": <integer 1-5>,\n'
    '  "required_capabilities": ["<capability>", ...],\n'
    '  "required_tools": ["<tool>", ...],\n'
    '  "needs_validation": <true|false>,\n'
    '  "ambiguity_flags": ["<short flag>", ...],\n'
    '  "implicit_requirements": "<requirements the prompt implies but never states>"\n'
    "}\n"
    "Do not invent prices, models, providers, or any other field. "
    "Omit fields you are unsure about."
)

_classifier_NO_MODEL_REASON = "blocked: no analysis model"


def analysis_budget_usd() -> float:
    """Per-call analysis spend cap in USD (env-overridable)."""
    try:
        value = float(os.getenv(ANALYSIS_BUDGET_ENV_VAR, "") or DEFAULT_ANALYSIS_BUDGET_USD)
    except (TypeError, ValueError):
        return DEFAULT_ANALYSIS_BUDGET_USD
    if value <= 0:
        return DEFAULT_ANALYSIS_BUDGET_USD
    return value


def resolve_analysis_model_id(db: Any = None) -> str | None:
    """Return the configured analysis model id, or ``None``.

    Policy: ``ANALYSIS_MODEL_ID`` env first; else the enabled DB model with
    the lowest input price; else ``None``.  Never raises: any DB problem
    yields ``None`` (callers stay deterministic).
    """
    pinned = (os.getenv(ANALYSIS_MODEL_ID_ENV_VAR) or "").strip()
    if pinned:
        return pinned
    if db is None:
        return None
    try:
        return _cheapest_priced_model_name(db)
    except Exception:
        return None


def _cheapest_priced_model_name(db: Any) -> str | None:
    """Enabled model name with the lowest non-null input price."""
    from sqlalchemy import select

    from .. import models as orm  # type: ignore[import-not-found]

    Model = orm.Model
    ModelPricing = orm.ModelPricing
    stmt = (
        select(Model, ModelPricing)
        .join(ModelPricing, ModelPricing.model_id == Model.id)
        .where(Model.is_enabled.is_(True))
        # Both prices must be known: an output price of None would make the
        # pre/post-call cost estimate silently $0.00 (SEC3-004).
        .where(ModelPricing.input_cost_per_1m.is_not(None))
        .where(ModelPricing.output_cost_per_1m.is_not(None))
        .order_by(
            ModelPricing.input_cost_per_1m.asc(),
            ModelPricing.output_cost_per_1m.asc(),
            Model.id.asc(),
        )
        .limit(1)
    )
    row = db.execute(stmt).first()
    if row is None:
        return None
    model = row[0]
    name = getattr(model, "name", None)
    return str(name) if name else None


def estimate_analysis_cost_usd(
    prompt: str,
    *,
    input_price_per_1m: float | None,
    output_price_per_1m: float | None,
    max_tokens: int = ANALYSIS_MAX_TOKENS,
) -> float | None:
    """Estimated analysis-call cost, or ``None`` when pricing is unknown.

    Unknown pricing is never treated as free: callers must skip the call.
    """
    if input_price_per_1m is None or output_price_per_1m is None:
        return None
    in_tokens = max(0, (len(ANALYSIS_SYSTEM_PROMPT) + len(prompt or "")) // 4)
    out_tokens = max(0, int(max_tokens))
    return (in_tokens * float(input_price_per_1m) + out_tokens * float(output_price_per_1m)) / 1_000_000.0


def _coerce_override(payload: Any) -> dict[str, Any]:
    """Keep only known classification fields with valid shapes."""
    if isinstance(payload, str):
        text = payload.strip()
        fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S | re.I)
        if fence:
            text = fence.group(1).strip()
        try:
            payload = json.loads(text)
        except (ValueError, TypeError):
            return {}
    if not isinstance(payload, Mapping):
        return {}
    out: dict[str, Any] = {}
    primary = payload.get("primary_domain")
    if isinstance(primary, str) and primary.strip().lower().replace("-", "_") in _ALLOWED_DOMAINS:
        out["primary_domain"] = primary.strip().lower().replace("-", "_")
    secondary: list[str] = []
    raw_secondary = payload.get("secondary_domains", payload.get("domains"))
    if isinstance(raw_secondary, (list, tuple)):
        for item in raw_secondary:
            token = str(item).strip().lower().replace("-", "_")
            if token in _ALLOWED_DOMAINS and token != out.get("primary_domain") and token not in secondary:
                secondary.append(token)
    if secondary:
        out["secondary_domains"] = secondary
    complexity = payload.get("complexity")
    if isinstance(complexity, bool):
        pass
    elif isinstance(complexity, (int, float)):
        out["complexity"] = max(1, min(5, int(complexity)))
    for key in ("required_capabilities", "capabilities", "required_tools", "tools", "ambiguity_flags"):
        values = payload.get(key)
        if isinstance(values, (list, tuple)):
            cleaned = [str(v).strip() for v in values if str(v).strip()]
            if cleaned:
                canonical = "required_capabilities" if "capab" in key else ("required_tools" if "tool" in key else key)
                if canonical in ("required_capabilities", "required_tools"):
                    out.setdefault(canonical, [])
                    for item in cleaned:
                        if item not in out[canonical]:
                            out[canonical].append(item)
                else:
                    out[key if key in ("ambiguity_flags",) else "ambiguity_flags"] = cleaned[:8]
    for key in ("needs_validation",):
        if payload.get(key) is True:
            out[key] = True
    implicit = payload.get("implicit_requirements")
    if isinstance(implicit, str) and implicit.strip():
        out["implicit_requirements"] = implicit.strip()[:500]
    usage = payload.get("usage")
    if isinstance(usage, Mapping):
        try:
            cost = float(usage.get("cost_usd", 0.0) or 0.0)
        except (TypeError, ValueError):
            cost = 0.0
        try:
            tokens = int(usage.get("total_tokens", 0) or 0)
        except (TypeError, ValueError):
            tokens = 0
        if cost or tokens:
            out["usage"] = {"cost_usd": max(0.0, cost), "total_tokens": max(0, tokens)}
    raw_cost = payload.get("cost_usd")
    if raw_cost is not None and "usage" not in out:
        try:
            out["usage"] = {"cost_usd": max(0.0, float(raw_cost)), "total_tokens": 0}
        except (TypeError, ValueError):
            pass
    return out


@dataclass
class AnalysisClassifier:
    """Callable wrapper around a cheap analysis model invocation.

    ``invoke`` performs the actual model call and returns either a parsed
    mapping, a JSON string, or a response-like object with a ``content``
    attribute.  When ``invoke`` is ``None`` (no transport configured) the
    classifier raises on call and the hybrid layer falls back to the
    deterministic profile at zero cost.
    """

    model_id: str
    invoke: Callable[..., Any] | None = None
    input_price_per_1m: float | None = None
    output_price_per_1m: float | None = None
    max_tokens: int = ANALYSIS_MAX_TOKENS
    budget_usd: float = DEFAULT_ANALYSIS_BUDGET_USD

    def __call__(self, prompt: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.invoke is None:
            raise RuntimeError(
                f"analysis model {self.model_id!r} selected but no gateway "
                "transport was injected; inject invoke= to enable semantic calls"
            )
        text = (prompt or "").strip()
        if not text:
            return {}
        if self.input_price_per_1m is not None and self.output_price_per_1m is not None:
            estimate = estimate_analysis_cost_usd(
                text,
                input_price_per_1m=self.input_price_per_1m,
                output_price_per_1m=self.output_price_per_1m,
                max_tokens=self.max_tokens,
            )
            if estimate is not None and estimate > self.budget_usd:
                return {}
        else:
            # Pricing is unknown, so spend cannot be bounded ex-ante. Refuse
            # the call instead of dispatching unbounded spend (SEC3-005).
            return {}
        raw = self.invoke(
            text,
            dict(context or {}),
            model_id=self.model_id,
            system_prompt=ANALYSIS_SYSTEM_PROMPT,
            max_tokens=self.max_tokens,
            temperature=ANALYSIS_TEMPERATURE,
        )
        content = getattr(raw, "content", raw)
        override = _coerce_override(content)
        if not override:
            return {}
        cost: float | None = None
        reported = getattr(raw, "cost_usd", None)
        try:
            cost = float(reported) if reported is not None else None
        except (TypeError, ValueError):
            cost = None
        if cost is None:
            usage = getattr(raw, "usage", None)
            if isinstance(usage, Mapping):
                try:
                    cost = float(usage.get("cost_usd", 0.0) or 0.0)
                except (TypeError, ValueError):
                    cost = None
        if cost is None:
            in_tokens = getattr(raw, "input_tokens", 0) or 0
            out_tokens = getattr(raw, "output_tokens", 0) or 0
            try:
                in_tokens = int(in_tokens)
                out_tokens = int(out_tokens)
            except (TypeError, ValueError):
                in_tokens, out_tokens = 0, 0
            if self.input_price_per_1m is not None and self.output_price_per_1m is not None:
                cost = (in_tokens * self.input_price_per_1m + out_tokens * self.output_price_per_1m) / 1_000_000.0
        try:
            cost_value = max(0.0, float(cost or 0.0))
        except (TypeError, ValueError):
            cost_value = 0.0
        if cost_value > self.budget_usd:
            return {}
        override["usage"] = {
            "cost_usd": cost_value,
            "total_tokens": (int(getattr(raw, "input_tokens", 0) or 0) + int(getattr(raw, "output_tokens", 0) or 0)),
        }
        return override


def build_analysis_classifier(
    model_id: str,
    *,
    invoke: Callable[..., Any] | None = None,
    input_price_per_1m: float | None = None,
    output_price_per_1m: float | None = None,
    max_tokens: int = ANALYSIS_MAX_TOKENS,
    budget_usd: float | None = None,
) -> AnalysisClassifier:
    """Build a ``(prompt, context) -> dict`` classifier for ``model_id``."""
    return AnalysisClassifier(
        model_id=model_id,
        invoke=invoke,
        input_price_per_1m=input_price_per_1m,
        output_price_per_1m=output_price_per_1m,
        max_tokens=max_tokens,
        budget_usd=budget_usd if budget_usd is not None else analysis_budget_usd(),
    )


def _pricing_for(db: Any, model_name: str) -> tuple[float | None, float | None]:
    """(input, output) price per 1M tokens for a model name, or (None, None)."""
    try:
        from sqlalchemy import select

        from .. import models as orm  # type: ignore[import-not-found]

        row = db.execute(select(orm.Model).where(orm.Model.name == model_name)).scalar_one_or_none()
        if row is None:
            return None, None
        pricing = db.execute(
            select(orm.ModelPricing)
            .where(orm.ModelPricing.model_id == row.id)
            .order_by(orm.ModelPricing.id.desc())
        ).scalars().first()
        if pricing is None:
            return None, None
        to_float = lambda v: None if v is None else float(v)
        return to_float(pricing.input_cost_per_1m), to_float(pricing.output_cost_per_1m)
    except Exception:
        return None, None


def get_analysis_classifier(
    db: Any = None,
    *,
    invoke: Callable[..., Any] | None = None,
) -> tuple[Callable[[str, dict[str, Any] | None], dict[str, Any]] | None, str]:
    """Return ``(classifier, reason)`` per the bootstrap policy.

    ``classifier`` is a ``(prompt, context) -> dict`` callable matching the
    frozen contract, or ``None`` when no analysis model is available.  The
    ``reason`` string always explains the outcome; when no model resolves it
    is exactly the ``blocked: no analysis model`` status consumed by the eval
    script.  Unknown pricing is never treated as free: without usable prices
    the pre-call estimate cannot be enforced, so the classifier still
    records only explicitly reported usage costs (defaulting to 0.0).
    """
    model_id = resolve_analysis_model_id(db)
    if model_id is None:
        if db is None and not (os.getenv(ANALYSIS_MODEL_ID_ENV_VAR) or "").strip():
            reason = f"{_classifier_NO_MODEL_REASON} (no {ANALYSIS_MODEL_ID_ENV_VAR} and no db)"
        else:
            reason = f"{_classifier_NO_MODEL_REASON} (no priced model found)"
        return None, reason
    input_price, output_price = (None, None)
    if db is not None:
        input_price, output_price = _pricing_for(db, model_id)
    classifier = build_analysis_classifier(
        model_id,
        invoke=invoke,
        input_price_per_1m=input_price,
        output_price_per_1m=output_price,
    )
    transport = "with injected transport" if invoke is not None else "transport not injected (calls raise until invoke= is provided)"
    return classifier, f"analysis model {model_id!r} selected; {transport}"


__all__ = [
    "ANALYSIS_MODEL_ID_ENV_VAR",
    "ANALYSIS_BUDGET_ENV_VAR",
    "ANALYSIS_MAX_TOKENS",
    "ANALYSIS_TEMPERATURE",
    "DEFAULT_ANALYSIS_BUDGET_USD",
    "ANALYSIS_SYSTEM_PROMPT",
    "AnalysisClassifier",
    "analysis_budget_usd",
    "resolve_analysis_model_id",
    "estimate_analysis_cost_usd",
    "build_analysis_classifier",
    "get_analysis_classifier",
]
