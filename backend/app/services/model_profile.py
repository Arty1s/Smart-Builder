"""Structured model profiles built strictly from persisted registry evidence.

``build_profiles`` reads ``Model`` rows plus their ``Provider``, ``ModelCapability``
and ``ModelPricing`` children and the free-form ``Model.extra`` JSON.  Nothing is
fabricated: absent pricing, benchmarks, modalities or capabilities stay ``None``
or empty.  Columns introduced by migration ``0010_model_intelligence``
(``lifecycle_status``, ``capability_tags``, ``release_info``, ``verified_at``)
are read defensively -- they may not exist in a schema created directly from
``Base.metadata`` -- and fall back to the equivalent key inside ``extra``.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping

from sqlalchemy import or_, select

try:  # package import (normal application path)
    from .. import models as _models
except ImportError:  # pragma: no cover - direct-file import in unit tests
    import models as _models  # type: ignore

__all__ = ["ModelProfile", "build_profiles"]


@dataclass
class ModelProfile:
    """One router-visible model, with every value grounded in a stored row."""

    model_id: int
    name: str
    display_name: str
    provider_id: int | None
    provider_name: str | None
    status: str  # active|degraded|experimental|deprecated|disabled|discovered
    enabled: bool
    healthy: bool
    capabilities: set[str] = field(default_factory=set)
    modalities: set[str] = field(default_factory=set)
    context_window: int | None = None
    max_output: int | None = None
    supports_tools: bool = False
    supports_streaming: bool = False
    supports_structured: bool = False
    input_cost: float | None = None  # USD per 1M tokens
    output_cost: float | None = None
    cached_cost: float | None = None
    pricing_verified_at: str | None = None
    benchmark: dict[str, float] = field(default_factory=dict)
    benchmark_samples: dict[str, int] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Defensive coercion helpers -- never manufacture a value.
# --------------------------------------------------------------------------- #


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    return {}


def _as_set(value: Any) -> set[str]:
    if value is None or isinstance(value, Mapping):
        return set()
    if isinstance(value, str):
        return {part.strip() for part in value.split(",") if part.strip()}
    try:
        return {str(item).strip() for item in value if item is not None and str(item).strip()}
    except TypeError:
        token = str(value).strip()
        return {token} if token else set()


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _as_int(value: Any) -> int | None:
    number = _as_float(value)
    if number is None:
        return None
    return int(number)


def _as_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    text = str(value).strip()
    return text or None


def _column_value(row: Any, name: str) -> Any:
    """Read a mapped attribute that may not exist in the deployed schema."""
    table = getattr(row, "__table__", None)
    if table is not None and name not in table.columns:
        return None
    return getattr(row, name, None)


def _select_pricing(rows: list[Any]) -> Any | None:
    """Pick the most recent USD price row; keep non-USD only when that is all we have."""
    if not rows:
        return None
    usd = [row for row in rows if str(getattr(row, "currency", "USD") or "USD").upper() == "USD"]
    pool = usd or rows

    def recency(row: Any) -> tuple[float, int]:
        moment = getattr(row, "effective_from", None)
        if isinstance(moment, datetime):
            try:
                stamp = moment.timestamp()
            except (ValueError, OverflowError):
                stamp = -1.0
        else:
            stamp = -1.0
        return stamp, int(getattr(row, "id", 0) or 0)

    return max(pool, key=recency)


def _infer_status(model: Any, extra: Mapping[str, Any]) -> str:
    """Persisted lifecycle wins; otherwise infer from verification/enabled flags."""
    lifecycle = _column_value(model, "lifecycle_status") or extra.get("lifecycle_status")
    if lifecycle is not None and str(lifecycle).strip():
        return str(lifecycle).strip().lower()
    verified = bool(getattr(model, "is_verified", False))
    enabled = bool(getattr(model, "is_enabled", False))
    if not verified:
        return "discovered"
    return "active" if enabled else "disabled"


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def build_profiles(db: Any, organization_id: int | None = None) -> list[ModelProfile]:
    """Build profiles for visible models.

    When ``organization_id`` is supplied a model is visible only if both it and
    its provider are either owned by that organization or global
    (``organization_id IS NULL``).  Without a filter the whole registry is
    returned.
    """
    model_cls = _models.Model
    provider_cls = _models.Provider
    capability_cls = _models.ModelCapability
    pricing_cls = _models.ModelPricing

    stmt = select(model_cls, provider_cls).join(
        provider_cls, model_cls.provider_id == provider_cls.id
    )
    if organization_id is not None:
        stmt = stmt.where(
            or_(
                model_cls.organization_id == organization_id,
                model_cls.organization_id.is_(None),
            ),
            or_(
                provider_cls.organization_id == organization_id,
                provider_cls.organization_id.is_(None),
            ),
        )
    linked = db.execute(stmt.order_by(model_cls.id)).all()
    if not linked:
        return []

    model_ids = [model.id for model, _ in linked]
    capabilities: dict[int, set[str]] = {}
    for row in db.execute(
        select(capability_cls).where(capability_cls.model_id.in_(model_ids))
    ).all():
        capability_row = row[0] if not isinstance(row, capability_cls) else row
        if capability_row.capability:
            capabilities.setdefault(capability_row.model_id, set()).add(
                str(capability_row.capability)
            )

    prices: dict[int, Any] = {}
    for row in db.execute(
        select(pricing_cls).where(pricing_cls.model_id.in_(model_ids))
    ).all():
        price_row = row[0] if not isinstance(row, pricing_cls) else row
        prices.setdefault(price_row.model_id, []).append(price_row)

    profiles: list[ModelProfile] = []
    for model, provider in linked:
        extra = _as_dict(getattr(model, "extra", None))
        out_extra = dict(extra)

        # Optional 0010 columns also have an ``extra`` fallback.
        for key in ("capability_tags", "release_info"):
            value = _column_value(model, key)
            if value is not None:
                out_extra.setdefault(key, value)
        column_verified_at = _column_value(model, "verified_at")
        if column_verified_at is not None:
            out_extra.setdefault("verified_at", _as_iso(column_verified_at))

        # Derived provider facts (used by eligibility for specific reasons).
        provider_enabled = bool(getattr(provider, "is_enabled", False))
        provider_healthy = bool(getattr(provider, "is_healthy", False))
        out_extra["provider_enabled"] = provider_enabled
        out_extra["provider_healthy"] = provider_healthy

        supports_tools = bool(getattr(model, "supports_tools", False)) or bool(
            extra.get("supports_tools")
        )
        supports_vision = bool(getattr(model, "supports_vision", False)) or bool(
            extra.get("supports_vision", extra.get("vision"))
        )
        supports_streaming = bool(extra.get("supports_streaming", False))
        supports_structured = bool(
            extra.get("supports_structured", extra.get("structured_output"))
        )

        caps = set(capabilities.get(model.id, set()))
        caps |= _as_set(extra.get("capabilities"))
        caps |= _as_set(out_extra.get("capability_tags"))
        for flag, name in (
            (supports_tools, "tools"),
            (supports_vision, "vision"),
            (supports_structured, "structured"),
            (supports_streaming, "streaming"),
        ):
            if flag:
                caps.add(name)

        raw_modalities = extra.get("modalities")
        modalities = _as_set(raw_modalities)
        if not modalities and supports_vision:
            modalities.add("image")

        benchmark_raw = _as_dict(extra.get("benchmark"))
        benchmark: dict[str, float] = {}
        for key, raw_value in benchmark_raw.items():
            parsed_value = _as_float(raw_value)
            if parsed_value is not None:
                benchmark[str(key)] = parsed_value
        samples_raw = _as_dict(extra.get("benchmark_samples"))
        benchmark_samples: dict[str, int] = {}
        for key, value in samples_raw.items():
            count = _as_int(value)
            if count is not None and count >= 0:
                benchmark_samples[str(key)] = count

        price_row = prices.get(model.id)
        selected = _select_pricing(price_row or [])
        input_cost = output_cost = cached_cost = None
        currency = None
        effective_from = None
        if selected is not None:
            input_cost = _as_float(getattr(selected, "input_cost_per_1m", None))
            output_cost = _as_float(getattr(selected, "output_cost_per_1m", None))
            cached_cost = _as_float(getattr(selected, "cached_cost_per_1m", None))
            currency = getattr(selected, "currency", None)
            effective_from = _as_iso(getattr(selected, "effective_from", None))
        if currency is not None:
            out_extra.setdefault("pricing_currency", currency)
        if effective_from is not None:
            out_extra.setdefault("pricing_effective_from", effective_from)

        verified_at = extra.get("pricing_verified_at", extra.get("verified_at"))
        if verified_at is None:
            verified_at = column_verified_at

        profiles.append(
            ModelProfile(
                model_id=model.id,
                name=str(model.name),
                display_name=str(model.display_name or model.name),
                provider_id=provider.id,
                provider_name=str(provider.name),
                status=_infer_status(model, extra),
                enabled=bool(getattr(model, "is_enabled", False)),
                healthy=provider_enabled and provider_healthy,
                capabilities=caps,
                modalities=modalities,
                context_window=_as_int(getattr(model, "context_window", None)),
                max_output=_as_int(getattr(model, "max_output_tokens", None)),
                supports_tools=supports_tools,
                supports_streaming=supports_streaming,
                supports_structured=supports_structured,
                input_cost=input_cost,
                output_cost=output_cost,
                cached_cost=cached_cost,
                pricing_verified_at=_as_iso(verified_at),
                benchmark=benchmark,
                benchmark_samples=benchmark_samples,
                extra=out_extra,
            )
        )
    return profiles
