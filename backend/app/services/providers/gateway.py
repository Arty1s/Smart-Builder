"""Provider selection, credential decryption, fallback and usage recording.

The gateway is DB-agnostic: callers register provider configurations (or inject
adapters directly, which is the recommended unit-test seam).  No credential is
ever logged, returned to callers, or stored on a gateway attribute in plain
text beyond the adapter's private field.
"""

from __future__ import annotations

import inspect
import os
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Mapping, Sequence

from .base import (
    ChatRequest,
    ChatResponse,
    ProviderAdapter,
    ProviderConnectionError,
    ProviderError,
    ProviderHTTPError,
    ProviderModel,
    ProviderTimeoutError,
    UsageRecord,
    redact,
)
from .mock_provider import MockProvider
from .opencode import (
    BLOCKER_MESSAGE,
    DEFAULT_MAX_TOKENS,
    OpenCodeAdapter,
    read_env_config,
)
from .openai_compatible import OpenAICompatibleAdapter

__all__ = ["ProviderConfig", "ProviderGateway"]

UsageCallback = Callable[[UsageRecord], None | Awaitable[None]]
DecryptFn = Callable[[str], str | bytes]


@dataclass
class ProviderConfig:
    """Declarative configuration for one provider.

    Attributes:
        provider_id: Stable identifier used by the rest of the platform.
        type: One of ``openai_compatible``, ``opencode``, or ``mock``.
        base_url: Endpoint base URL (not needed for mock).
        api_key: Plaintext key supplied by the caller (prefer
            ``encrypted_api_key`` in persisted configurations).
        encrypted_api_key: Fernet ciphertext decrypted via the gateway's
            ``decrypt_fn`` hook; never decrypted for logging.
        fallback_provider_ids: Ordered list of providers to try on 5xx/timeout.
        enabled: Disabled providers are skipped by the gateway.
        options: Extra adapter kwargs (timeout, allowed_hosts, api_key_env,
            cli_orchestration, inference_api, etc.).
    """

    provider_id: str
    type: str
    base_url: str | None = None
    api_key: str | None = None
    encrypted_api_key: str | None = None
    fallback_provider_ids: list[str] = field(default_factory=list)
    enabled: bool = True
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, provider_id: str, data: Mapping[str, Any]) -> "ProviderConfig":
        """Build a config from an API/DB mapping, ignoring unknown keys."""
        options = dict(data.get("options") or {})
        known = {"provider_id", "id", "type", "provider_type", "base_url", "api_key",
                 "encrypted_api_key", "api_key_encrypted", "fallback_provider_ids",
                 "fallback_chain", "enabled", "is_enabled"}
        for key, value in data.items():
            if key in known:
                continue
            if key in {"timeout", "max_retries", "allowed_hosts", "allow_private_hosts",
                       "api_key_env", "cli_orchestration", "inference_api", "client", "sleep_fn",
                       "echo_prefix", "latency_ms", "models", "backoff_base", "models_path",
                       "max_tokens_cap", "max_budget_usd", "require_key"}:
                options[key] = value
        return cls(
            provider_id=str(data.get("provider_id") or data.get("id") or provider_id),
            type=str(data.get("type") or data.get("provider_type") or "openai_compatible"),
            base_url=data.get("base_url"),
            api_key=data.get("api_key"),
            encrypted_api_key=data.get("encrypted_api_key") or data.get("api_key_encrypted"),
            fallback_provider_ids=list(data.get("fallback_provider_ids") or data.get("fallback_chain") or []),
            enabled=bool(data.get("enabled", data.get("is_enabled", True))),
            options=options,
        )

    def __repr__(self) -> str:
        """Never render a plaintext credential (also protects gateway repr)."""
        return (
            f"<ProviderConfig provider_id={self.provider_id!r} type={self.type!r} "
            f"api_key={redact(self.api_key)} "
            f"encrypted_api_key={redact(self.encrypted_api_key)} "
            f"fallback_provider_ids={self.fallback_provider_ids!r} enabled={self.enabled}>"
        )


class ProviderGateway:
    """Select adapters by ``provider.type`` and orchestrate fallback.

    Fallback policy: the primary provider is always attempted; on timeout,
    connection failure, or HTTP 5xx the gateway tries the next provider in the
    chain, skipping disabled/unregistered providers and any whose health check
    fails.  HTTP 4xx (including exhausted 429 retries) is a client error and is
    re-raised without fallback.

    Args:
        adapters: Pre-built adapters keyed by provider id (test seam).
        configs: Provider configurations keyed by provider id.
        decrypt_fn: Callable decrypting ``encrypted_api_key`` to a string/bytes.
        usage_callback: Sync or async callable receiving each :class:`UsageRecord`.
        default_timeout: Default HTTP timeout for built adapters.
    """

    ADAPTER_TYPES: dict[str, type[ProviderAdapter]] = {
        "openai_compatible": OpenAICompatibleAdapter,
        "opencode": OpenCodeAdapter,
        "mock": MockProvider,
    }

    def __init__(
        self,
        *,
        adapters: Mapping[str, ProviderAdapter] | None = None,
        configs: Mapping[str, ProviderConfig | Mapping[str, Any]] | None = None,
        decrypt_fn: DecryptFn | None = None,
        usage_callback: UsageCallback | None = None,
        default_timeout: float = 30.0,
    ) -> None:
        self._adapters: dict[str, ProviderAdapter] = dict(adapters or {})
        self._configs: dict[str, ProviderConfig] = {}
        self.decrypt_fn = decrypt_fn
        self.usage_callback = usage_callback
        self.default_timeout = float(default_timeout)
        self.usage_records: list[UsageRecord] = []
        self.last_provider_id: str | None = None
        for provider_id, raw_config in (configs or {}).items():
            config = (
                raw_config
                if isinstance(raw_config, ProviderConfig)
                else ProviderConfig.from_mapping(provider_id, raw_config)
            )
            self.register_provider(config)

    @classmethod
    def from_env(
        cls,
        *,
        usage_callback: UsageCallback | None = None,
        require_key: bool = True,
    ) -> "ProviderGateway":
        """Build the real OpenCode provider plus a mock 5xx fallback from env.

        Only ``OPENCODE_BASE_URL``, ``OPENCODE_API_KEY``, ``OPENCODE_TIMEOUT_S``
        and ``OPENCODE_MAX_BUDGET_USD`` are consulted.  With no key the default
        ``require_key=True`` raises :class:`ProviderError` carrying the exact
        BLOCKER message instead of making an anonymous network call.
        """
        env = read_env_config()
        if require_key and not env.api_key:
            raise ProviderError(BLOCKER_MESSAGE)
        primary = ProviderConfig(
            provider_id="opencode",
            type="opencode",
            base_url=env.base_url,
            api_key=env.api_key,
            fallback_provider_ids=["mock"],
            options={
                "timeout": env.timeout_s,
                "models_path": env.models_path,
                "max_tokens_cap": DEFAULT_MAX_TOKENS,
                "max_budget_usd": env.max_budget_usd,
                "cli_orchestration": False,
                "inference_api": True,
            },
        )
        fallback = ProviderConfig(
            provider_id="mock",
            type="mock",
            # Deterministic, explicitly flagged as mock in all responses.
            options={"echo_prefix": "mock fallback echo:"},
        )
        return cls(
            configs={"opencode": primary, "mock": fallback},
            usage_callback=usage_callback,
            default_timeout=env.timeout_s,
        )

    @property
    def providers(self) -> tuple[str, ...]:
        """All registered provider ids, in registration order."""
        return tuple(self._configs)

    def get_adapter(self, provider_id: str) -> ProviderAdapter | None:
        """Return a registered adapter, building it lazily if necessary."""
        adapter = self._adapters.get(provider_id)
        if adapter is not None:
            return adapter
        config = self._configs.get(provider_id)
        if config is None:
            return None
        adapter = self._build_adapter(config)
        self._adapters[provider_id] = adapter
        return adapter

    def register_provider(self, config: ProviderConfig) -> None:
        """Register a provider config without eagerly resolving credentials."""
        self._configs[config.provider_id] = config

    def register_adapter(
        self,
        provider_id: str,
        adapter: ProviderAdapter,
        *,
        fallback_provider_ids: Sequence[str] | None = None,
        enabled: bool = True,
    ) -> None:
        """Inject an adapter directly (primary unit-test seam)."""
        self._adapters[provider_id] = adapter
        config = self._configs.get(provider_id)
        if config is None:
            config = ProviderConfig(
                provider_id=provider_id,
                type=getattr(adapter, "provider_type", "unknown"),
                enabled=enabled,
            )
            self._configs[provider_id] = config
        config.enabled = enabled
        if fallback_provider_ids is not None:
            config.fallback_provider_ids = list(fallback_provider_ids)

    def _resolve_api_key(self, config: ProviderConfig, options: dict[str, Any]) -> str | None:
        """Resolve a key from params, env var name, or the decryption hook."""
        api_key = config.api_key
        if api_key is None and options.get("api_key_env"):
            api_key = os.getenv(str(options["api_key_env"]))
        if api_key is None and config.encrypted_api_key is not None:
            if self.decrypt_fn is None:
                raise ProviderError(
                    f"decrypt_fn is required for encrypted credentials of provider {config.provider_id!r}"
                )
            decrypted = self.decrypt_fn(config.encrypted_api_key)
            api_key = decrypted.decode("utf-8") if isinstance(decrypted, bytes) else decrypted
        return api_key

    def _build_adapter(self, config: ProviderConfig) -> ProviderAdapter:
        """Instantiate the adapter matching ``config.type``."""
        provider_type = config.type.strip().lower()
        adapter_cls = self.ADAPTER_TYPES.get(provider_type)
        if adapter_cls is None:
            raise ProviderError(f"Unknown provider type {provider_type!r}")
        options = dict(config.options)
        if provider_type == "mock":
            return MockProvider(**options)
        api_key = self._resolve_api_key(config, options)
        options.pop("api_key_env", None)
        options.setdefault("timeout", self.default_timeout)
        if provider_type == "opencode":
            options.setdefault("cli_orchestration", True)
            options.setdefault("inference_api", True)
            return OpenCodeAdapter(base_url=config.base_url, api_key=api_key, **options)
        options.pop("cli_orchestration", None)
        options.pop("inference_api", None)
        return OpenAICompatibleAdapter(base_url=config.base_url, api_key=api_key, **options)

    def _fallback_chain(
        self, provider_id: str, override: Sequence[str] | None
    ) -> list[str]:
        config = self._configs.get(provider_id)
        fallbacks = list(override) if override is not None else (
            list(config.fallback_provider_ids) if config is not None else []
        )
        chain = [provider_id]
        for candidate in fallbacks:
            if candidate not in chain:
                chain.append(candidate)
        return chain

    async def _safe_health_check(self, adapter: ProviderAdapter) -> bool:
        """Best-effort health check; a broken fallback is simply skipped."""
        try:
            return bool(await adapter.health_check())
        except Exception:
            return False

    async def _record_usage(
        self, provider_id: str, request: ChatRequest, response: ChatResponse
    ) -> None:
        """Append and dispatch measured token consumption."""
        record = UsageRecord(
            provider_id=provider_id,
            model=request.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cached_tokens=response.cached_tokens,
            latency_ms=response.latency_ms,
            is_mock=bool(response.is_mock or getattr(self._adapters.get(provider_id), "is_mock", False)),
        )
        self.usage_records.append(record)
        if self.usage_callback is not None:
            result = self.usage_callback(record)
            if inspect.isawaitable(result):
                await result

    async def chat(
        self,
        provider_id: str | ChatRequest | None = None,
        request: ChatRequest | str | None = None,
        *,
        fallback_provider_ids: Sequence[str] | None = None,
    ) -> ChatResponse:
        """Execute a chat call with 5xx/timeout failover.

        Both ``chat(provider_id, request)`` and ``chat(request, provider_id)``
        are accepted; with a single registered provider, ``chat(request)`` also
        works.

        Args:
            provider_id: Primary provider id (or a request in swapped form).
            request: Provider-agnostic chat request (or provider id when swapped).
            fallback_provider_ids: Optional per-call override of the fallback chain.

        Returns:
            The first successful :class:`ChatResponse`.

        Raises:
            ProviderError: When every candidate fails, or a non-retryable error
                (4xx) occurs.  The last failures are chained as causes.
        """
        if isinstance(provider_id, ChatRequest):
            provider_id, request = (request if isinstance(request, str) else None), provider_id
        if provider_id is None:
            registered = self.providers
            if len(registered) != 1:
                raise ProviderError("provider_id is required when multiple providers are registered")
            provider_id = registered[0]
        if not isinstance(request, ChatRequest):
            raise ProviderError("A ChatRequest is required for gateway.chat")
        chain = self._fallback_chain(provider_id, fallback_provider_ids)
        last_error: ProviderError | None = None
        for index, candidate_id in enumerate(chain):
            adapter = self.get_adapter(candidate_id)
            config = self._configs.get(candidate_id)
            if adapter is None or (config is not None and not config.enabled):
                continue
            if index > 0 and not await self._safe_health_check(adapter):
                continue
            try:
                response = await adapter.chat(request)
            except (ProviderTimeoutError, ProviderConnectionError) as exc:
                last_error = exc
                continue
            except ProviderHTTPError as exc:
                if 500 <= exc.status_code < 600:
                    last_error = exc
                    continue
                raise
            self.last_provider_id = candidate_id
            await self._record_usage(candidate_id, request, response)
            return response
        if last_error is not None:
            raise ProviderError(
                f"All providers failed in fallback chain {chain!r}: {last_error}"
            ) from last_error
        raise ProviderError(f"No usable provider in fallback chain {chain!r}")

    async def list_models(self, provider_id: str) -> list[ProviderModel]:
        """Return models advertised by a single provider."""
        adapter = self.get_adapter(provider_id)
        if adapter is None:
            raise ProviderError(f"Unknown provider {provider_id!r}")
        return await adapter.list_models()

    async def health_check(self, provider_id: str) -> bool:
        """Check a single provider's health."""
        adapter = self.get_adapter(provider_id)
        if adapter is None:
            return False
        return await self._safe_health_check(adapter)

    def is_mock(self, provider_id: str) -> bool:
        """Return True if the provider is a mock (never presented as real)."""
        adapter = self.get_adapter(provider_id)
        return bool(adapter is not None and getattr(adapter, "is_mock", False))
