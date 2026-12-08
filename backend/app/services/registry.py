"""Model registry service (CRUD, verification status, eligibility filtering).

All functions take a SQLAlchemy :class:`~sqlalchemy.orm.Session` as their first
argument.  The ORM class is resolved lazily from ``backend.app.models`` so this
module imports cleanly even before the database layer exists.  Fields absent
from the deployed schema are silently skipped; values the caller did not supply
remain ``None`` -- capabilities, prices, and versions are never invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID

from sqlalchemy import Integer, inspect, select
from sqlalchemy.orm import Session

from .providers.base import ChatRequest, ChatResponse
from .providers.gateway import ProviderGateway

__all__ = [
    "ModelRegistry",
    "ModelTestResult",
    "find_model",
    "register",
    "update",
    "disable",
    "test_model",
    "get_eligible",
]

_MODEL_CLASS_NAMES = (
    "Model",
    "RegisteredModel",
    "ModelRegistryEntry",
    "ModelCatalogEntry",
    "ModelEntry",
    "ModelConfig",
    "ModelRegistry",
)
_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "model_id": ("model_id", "external_id", "model_name", "name"),
    "name": ("name", "display_name", "label"),
    "context_window": ("context_window", "context_length", "max_context"),
    "max_output_tokens": ("max_output_tokens", "max_tokens"),
    "supports_tools": ("supports_tools", "tool_support", "tools_supported"),
    "supports_streaming": ("supports_streaming", "streaming_supported", "stream_support"),
    "capabilities": ("capabilities", "supported_capabilities"),
    "pricing": ("pricing", "price", "price_per_million"),
    "verified": ("verified", "is_verified"),
    "enabled": ("enabled", "is_enabled", "active"),
    "model_version": ("model_version", "version"),
    "last_tested_at": ("last_tested_at", "tested_at"),
    "last_error": ("last_error", "test_error"),
    "discovered_at": ("discovered_at",),
    "source": ("source", "discovery_source"),
    "disabled_at": ("disabled_at", "deactivated_at"),
}
#: Metadata with no dedicated column is stored inside a JSON ``extra`` column.
_EXTRA_FIELDS = frozenset(
    {
        "capabilities", "pricing", "model_version", "source", "discovered_at",
        "last_verified_at", "last_tested_at", "last_error", "supports_streaming",
        "version", "is_mock", "methodology", "benchmark_version", "category",
        "date", "cached_tokens", "cost_usd", "supports_tools",
    }
)


def _column(target: Any, name: str) -> Any:
    """Return the SQLAlchemy column object for ``name``, if mapped."""
    table = getattr(target, "__table__", None)
    if table is not None and name in table.columns:
        return table.columns[name]
    return None



def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _column_names(target: Any) -> tuple[str, ...]:
    """Return mapped column names for a class or instance."""
    table = getattr(target, "__table__", None)
    if table is not None:
        return tuple(table.columns.keys())
    try:
        return tuple(inspect(target).columns.keys())
    except Exception:  # pragma: no cover - non-mapped targets
        return ()


def _candidate_names(field: str) -> tuple[str, ...]:
    return (field,) + _FIELD_ALIASES.get(field, ())


def _set_fields(row: Any, values: Mapping[str, Any]) -> list[str]:
    """Set only columns that exist on the row; return the names set.

    Values for fields without a dedicated column are stored in a JSON ``extra``
    dict when one exists.  ``None`` is never written into a non-nullable column;
    the schema default applies instead, and the unknown state is kept in
    ``extra``.  Numeric strings are coerced for integer FK columns.
    """
    columns = set(_column_names(row))
    applied: list[str] = []
    for field, value in values.items():
        placed = False
        for candidate in _candidate_names(field):
            if candidate not in columns:
                continue
            column = _column(row, candidate)
            coerced = value
            if (
                coerced is not None
                and isinstance(getattr(column, "type", None), Integer)
                and isinstance(coerced, str)
                and coerced.isdigit()
            ):
                coerced = int(coerced)
            if coerced is None and column is not None and column.nullable is False:
                continue
            setattr(row, candidate, coerced)
            applied.append(candidate)
            placed = True
            break
        if not placed and "extra" in columns and field in _EXTRA_FIELDS:
            extra = dict(getattr(row, "extra", None) or {})
            extra[field] = value
            setattr(row, "extra", extra)
    return applied


def _read(row: Any, field: str, default: Any = None) -> Any:
    """Read a field from a column, alias, or the JSON ``extra`` dict."""
    if row is None:
        return default
    for candidate in _candidate_names(field):
        if hasattr(row, candidate):
            return getattr(row, candidate)
    extra = getattr(row, "extra", None)
    if isinstance(extra, Mapping) and field in extra:
        return extra[field]
    return default


def _model_class() -> Any:
    """Resolve the registered-model ORM class from ``backend.app.models``."""
    try:
        from .. import models  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "backend.app.models is required for registry database operations"
        ) from exc
    for name in _MODEL_CLASS_NAMES:
        candidate = getattr(models, name, None)
        if isinstance(candidate, type) and _column_names(candidate):
            return candidate
    for candidate in vars(models).values():
        if isinstance(candidate, type):
            columns = set(_column_names(candidate))
            if "provider_id" in columns and ({"model_id", "external_id", "name", "model_name"} & columns):
                return candidate
    raise RuntimeError("No registered-model SQLAlchemy class found in backend.app.models")


def find_model(db: Session, ref: Any) -> Any | None:
    """Find a model by ORM id, mapping of fields, or bare model id.

    Args:
        db: Active SQLAlchemy session.
        ref: A mapped instance (returned unchanged), primary key value, a
            mapping such as ``{"provider_id": "p1", "model_id": "m1"}``, or a
            plain model-id string.
    """
    model_cls = _model_class()
    if isinstance(ref, model_cls):
        return ref
    if isinstance(ref, (int, UUID)):
        return db.get(model_cls, ref)
    criteria: Mapping[str, Any] = {"model_id": str(ref)} if not isinstance(ref, Mapping) else ref
    columns = set(_column_names(model_cls))
    filters = []
    for field, value in criteria.items():
        for candidate in _candidate_names(field):
            if candidate in columns:
                column = _column(model_cls, candidate)
                if (
                    isinstance(value, str)
                    and value.isdigit()
                    and isinstance(getattr(column, "type", None), Integer)
                ):
                    value = int(value)
                filters.append(getattr(model_cls, candidate) == value)
                break
    stmt = select(model_cls)
    if filters:
        stmt = stmt.where(*filters)
    return db.execute(stmt).scalar_one_or_none()


def register(
    db: Session,
    *,
    provider_id: str,
    model_id: str,
    name: str | None = None,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    supports_tools: bool | None = None,
    supports_streaming: bool | None = None,
    capabilities: list[str] | None = None,
    pricing: dict[str, float] | None = None,
    model_version: str | None = None,
    verified: bool = False,
    enabled: bool = False,
    source: str = "manual",
    **extra: Any,
) -> Any:
    """Insert or update a model row with only caller-supplied facts.

    Unknown values stay ``None``.  New rows default to ``verified=False`` and
    ``enabled=False`` so no model becomes routable without explicit approval.
    Extra keyword arguments are applied only when a matching column exists.
    """
    row = find_model(db, {"provider_id": provider_id, "model_id": model_id})
    if row is None:
        row = _model_class()()
    values: dict[str, Any] = {
        "provider_id": provider_id,
        "model_id": model_id,
        "name": name,
        "context_window": context_window,
        "max_output_tokens": max_output_tokens,
        "supports_tools": supports_tools,
        "supports_streaming": supports_streaming,
        "capabilities": capabilities,
        "pricing": pricing,
        "model_version": model_version,
        "verified": verified,
        "enabled": enabled,
        "source": source,
    }
    values.update(extra)
    _set_fields(row, values)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update(db: Session, ref: Any, **fields: Any) -> Any:
    """Update explicitly supplied fields (``None`` is a valid new value)."""
    row = find_model(db, ref)
    if row is None:
        raise LookupError("Model not found")
    _set_fields(row, fields)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def disable(db: Session, ref: Any) -> Any:
    """Disable a model so routing filters exclude it."""
    values: dict[str, Any] = {"enabled": False, "disabled_at": _now()}
    return update(db, ref, **values)


@dataclass
class ModelTestResult:
    """Outcome of a health + chat ping against a registered model."""

    provider_id: str
    model_id: str
    healthy: bool
    chat_ok: bool
    passed: bool
    latency_ms: float
    input_tokens: int
    output_tokens: int
    error: str | None
    is_mock: bool


async def test_model(
    db: Session,
    gateway: ProviderGateway,
    ref: Any,
    *,
    prompt: str = "ping",
    max_tokens: int = 8,
) -> ModelTestResult:
    """Ping a model via gateway health check and chat completion.

    On success (or verified failure) the registry row's ``verified``,
    ``last_tested_at`` and ``last_error`` columns are updated when present.
    A mock provider result is flagged ``is_mock`` and never marked verified.
    """
    row = find_model(db, ref)
    provider_id = _read(row, "provider_id") or (ref.get("provider_id") if isinstance(ref, Mapping) else None)
    model_id = _read(row, "model_id") or (
        ref.get("model_id") if isinstance(ref, Mapping) else str(ref)
    )
    if not provider_id or not model_id:
        raise ValueError("provider_id and model_id are required to test a model")

    healthy = await gateway.health_check(str(provider_id))
    error: str | None = None
    response: ChatResponse | None = None
    try:
        response = await gateway.chat(
            str(provider_id),
            ChatRequest(
                messages=[{"role": "user", "content": prompt}],
                model=str(model_id),
                max_tokens=max_tokens,
            ),
        )
    except Exception as exc:  # provider errors are surfaced in the result
        error = str(exc)
    chat_ok = response is not None
    is_mock = bool(
        (response is not None and response.is_mock) or gateway.is_mock(str(provider_id))
    )
    passed = bool(healthy and chat_ok and error is None and not is_mock)
    result = ModelTestResult(
        provider_id=str(provider_id),
        model_id=str(model_id),
        healthy=healthy,
        chat_ok=chat_ok,
        passed=passed,
        latency_ms=response.latency_ms if response else 0.0,
        input_tokens=response.input_tokens if response else 0,
        output_tokens=response.output_tokens if response else 0,
        error=error,
        is_mock=is_mock,
    )
    if row is not None:
        update(
            db,
            row,
            verified=passed,
            last_tested_at=_now(),
            last_error=error or (None if passed else "health check failed" if not healthy else None),
        )
    return result


def _capabilities(row: Any) -> set[str]:
    """Normalize a stored capability list/string to lowercase names."""
    raw = _read(row, "capabilities")
    if isinstance(raw, str):
        items: Iterable[Any] = raw.replace(",", " ").split()
    elif isinstance(raw, (list, tuple, set, frozenset)):
        items = raw
    else:
        items = ()
    caps = {str(item).strip().lower() for item in items if str(item).strip()}
    if _read(row, "supports_tools"):
        caps.add("tools")
    if _read(row, "supports_streaming"):
        caps.add("streaming")
    return caps


def get_eligible(
    db: Session,
    *,
    provider_ids: Sequence[str] | None = None,
    capability: str | Iterable[str] | None = None,
    min_context_window: int | None = None,
    require_tools: bool = False,
    require_streaming: bool = False,
    verified_only: bool = False,
    include_disabled: bool = False,
) -> list[Any]:
    """Return models satisfying hard routing filters.

    Unknown flags and context windows cause a model to be excluded when the
    corresponding requirement is set; they are never assumed to be supported.
    """
    rows = db.execute(select(_model_class())).scalars().all()
    required_caps = (
        {capability.lower()} if isinstance(capability, str)
        else {str(item).lower() for item in capability} if capability is not None
        else set()
    )
    eligible: list[Any] = []
    for row in rows:
        if not include_disabled and not _read(row, "enabled"):
            continue
        if verified_only and not _read(row, "verified"):
            continue
        if provider_ids is not None and _read(row, "provider_id") not in provider_ids:
            continue
        if min_context_window is not None:
            context = _read(row, "context_window")
            if not isinstance(context, int) or context < min_context_window:
                continue
        caps = _capabilities(row)
        if required_caps and not required_caps.issubset(caps):
            continue
        if require_tools and not _read(row, "supports_tools") and "tools" not in caps:
            continue
        if require_streaming and not _read(row, "supports_streaming") and "streaming" not in caps:
            continue
        eligible.append(row)
    return eligible


class ModelRegistry:
    """Convenience wrapper exposing the module-level registry functions."""

    find_model = staticmethod(find_model)
    register = staticmethod(register)
    update = staticmethod(update)
    disable = staticmethod(disable)
    test_model = staticmethod(test_model)
    get_eligible = staticmethod(get_eligible)
