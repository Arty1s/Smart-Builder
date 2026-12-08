"""Provider-driven and manual model discovery/verification.

Discovered models are always inserted as ``verified=False, enabled=False``:
discovery observes facts, it does not grant routing eligibility.  Verification
checks only advertised flags and an optional live ping; any unknown capability
or price is left as ``None`` rather than guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from sqlalchemy.orm import Session

from . import registry as registry_service
from .providers.base import ProviderError, ProviderModel
from .providers.gateway import ProviderGateway

__all__ = ["DiscoveryResult", "ModelDiscovery", "discover_from_provider", "verify_compatibility", "register_manual"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class DiscoveryResult:
    """Summary of one discovery pass."""

    provider_id: str
    discovered: list[Any] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


async def discover_from_provider(
    provider_id: str,
    db: Session,
    *,
    gateway: ProviderGateway | None = None,
) -> DiscoveryResult:
    """Pull ``/models`` and insert previously unseen models as disabled/unverified.

    Args:
        provider_id: Provider to query.
        db: Active SQLAlchemy session.
        gateway: Gateway used for ``list_models``.  Required for a live pull.

    Returns:
        A :class:`DiscoveryResult` listing inserted rows, duplicate ids, and
        provider errors.  Provider failures are recorded, never fabricated.
    """
    if gateway is None:
        raise ValueError("gateway is required to discover models from a provider")
    result = DiscoveryResult(provider_id=provider_id)
    try:
        models: Sequence[ProviderModel] = await gateway.list_models(provider_id)
    except ProviderError as exc:
        result.errors.append(str(exc))
        return result
    for model in models:
        existing = registry_service.find_model(
            db, {"provider_id": provider_id, "model_id": model.id}
        )
        if existing is not None:
            result.skipped.append(model.id)
            continue
        try:
            row = registry_service.register(
                db,
                provider_id=provider_id,
                model_id=model.id,
                name=model.name,
                context_window=model.context_window,
                max_output_tokens=model.max_output_tokens,
                supports_tools=model.supports_tools,
                supports_streaming=model.supports_streaming,
                capabilities=list(model.capabilities) if model.capabilities else None,
                pricing=dict(model.pricing) if model.pricing else None,
                model_version=model.version,
                verified=False,
                enabled=False,
                source="discovery",
                discovered_at=_now(),
            )
        except Exception as exc:  # keep other models discoverable
            result.errors.append(f"{model.id}: {exc}")
            continue
        result.discovered.append(row)
    return result


async def verify_compatibility(
    ref: Any,
    db: Session,
    *,
    gateway: ProviderGateway | None = None,
    require_context_window: int | None = None,
    require_tools: bool = False,
    require_streaming: bool = False,
    ping: bool = False,
) -> bool:
    """Verify advertised metadata (and optionally a live ping).

    Args:
        ref: Model row, primary key, or mapping identifying the model.
        db: Active SQLAlchemy session.
        gateway: Required only when ``ping=True``.
        require_context_window: Minimum advertised context window, if any.
        require_tools: Require advertised tool support.
        require_streaming: Require advertised streaming support.
        ping: Also require a successful health check + chat ping.

    Returns:
        ``True`` only when every requested check passes; marks ``verified``
        on the row in that case.  Unknown flags fail the corresponding check
        rather than being treated as supported.
    """
    row = registry_service.find_model(db, ref)
    if row is None:
        return False
    context = registry_service._read(row, "context_window")
    supports_tools = registry_service._read(row, "supports_tools")
    supports_streaming = registry_service._read(row, "supports_streaming")
    if require_context_window is not None:
        if not isinstance(context, int) or context < require_context_window:
            return False
    if require_tools and not bool(supports_tools):
        return False
    if require_streaming and not bool(supports_streaming):
        return False
    if ping:
        if gateway is None:
            raise ValueError("gateway is required for a live verification ping")
        provider_id = registry_service._read(row, "provider_id")
        model_id = registry_service._read(row, "model_id")
        outcome = await registry_service.test_model(
            db, gateway, {"provider_id": provider_id, "model_id": model_id}
        )
        if not outcome.passed:
            return False
    registry_service.update(
        db, row, verified=True, last_verified_at=_now(), last_error=None
    )
    return True


def register_manual(
    db: Session,
    *,
    provider_id: str,
    model_id: str,
    verified: bool = False,
    enabled: bool = False,
    **fields: Any,
) -> Any:
    """Manually register a model (alternative to provider discovery)."""
    return registry_service.register(
        db,
        provider_id=provider_id,
        model_id=model_id,
        verified=verified,
        enabled=enabled,
        source="manual",
        **fields,
    )


class ModelDiscovery:
    """Object-oriented facade over the discovery functions."""

    def __init__(self, gateway: ProviderGateway, db: Session) -> None:
        self.gateway = gateway
        self.db = db

    async def discover_from_provider(self, provider_id: str) -> DiscoveryResult:
        """Discover models from one provider using this instance's gateway."""
        return await discover_from_provider(provider_id, self.db, gateway=self.gateway)

    async def verify_compatibility(self, ref: Any, **kwargs: Any) -> bool:
        """Verify a discovered model, defaulting to this instance's gateway."""
        kwargs.setdefault("gateway", self.gateway)
        return await verify_compatibility(ref, self.db, **kwargs)

    def register_manual(self, provider_id: str, model_id: str, **fields: Any) -> Any:
        """Manually register a model using this instance's session."""
        return register_manual(self.db, provider_id=provider_id, model_id=model_id, **fields)
