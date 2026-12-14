"""Provider selection, credential decryption, fallback and usage recording.

The gateway is DB-agnostic: callers register provider configurations (or inject
adapters directly, which is the recommended unit-test seam).  No credential is
ever logged, returned to callers, or stored on a gateway attribute in plain
text beyond the adapter's private field.
"""

from __future__ import annotations

import inspect
import os
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Mapping, Sequence

from .anthropic import AnthropicAdapter
from .base import (
    ChatRequest,
    ChatResponse,
    ImageRequest,
    ImageResponse,
    ProviderAdapter,
    ProviderConnectionError,
    ProviderError,
    ProviderHTTPError,
    ProviderModel,
    ModelLockViolation,
    ProviderTimeoutError,
    UsageRecord,
    redact,
)
from .circuit import DEFAULT_COOLDOWN_S, DEFAULT_FAILURE_THRESHOLD, CircuitBreaker
from .gemini import GeminiAdapter
from .mock_provider import MockProvider
from .openai import OpenAIAdapter
from .opencode import (
    BLOCKER_MESSAGE,
    DEFAULT_MAX_TOKENS,
    OpenCodeAdapter,
    read_env_config,
)
from .openai_compatible import OpenAICompatibleAdapter

__all__ = ["ProviderConfig", "ProviderGateway", "ModelLockViolation",
           "set_model_lock", "clear_model_lock", "get_model_lock"]

# Model lock contextvar: holds (provider_id | None, model | None) when active.
_MODEL_LOCK: ContextVar = ContextVar("provider_model_lock", default=None)


def set_model_lock(provider_id=None, model=None):
    return _MODEL_LOCK.set((provider_id, model))


def clear_model_lock(token):
    try:
        _MODEL_LOCK.reset(token)
    except Exception:
        pass


def get_model_lock():
    return _MODEL_LOCK.get()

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
        disabled_reason: Explicit, secret-free explanation when a provider is
            skipped (for example a missing credential).  ``None`` when usable.
    """

    provider_id: str
    type: str
    base_url: str | None = None
    api_key: str | None = None
    encrypted_api_key: str | None = None
    fallback_provider_ids: list[str] = field(default_factory=list)
    enabled: bool = True
    options: dict[str, Any] = field(default_factory=dict)
    disabled_reason: str | None = None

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
            f"fallback_provider_ids={self.fallback_provider_ids!r} enabled={self.enabled} "
            f"disabled_reason={self.disabled_reason!r}>"
        )


class ProviderGateway:
    """Select adapters by ``provider.type`` and orchestrate fallback.

    Fallback policy: the primary provider is attempted unless its circuit is
    open; on timeout, connection failure, or HTTP 5xx the gateway tries the next
    provider in the chain, skipping disabled/unregistered providers, providers
    whose circuit is open, and any whose health check fails.  HTTP 4xx
    (including exhausted 429 retries) is a client error and is re-raised
    without fallback.

    A provider type that needs a credential is disabled at registration when no
    key can be resolved (``api_key``, ``api_key_env``, or ``encrypted_api_key``);
    :meth:`disabled_reason` explains why.  Injected adapters are trusted to hold
    their own credentials and are not disabled by this rule.  Mock providers
    need no credential and always remain explicitly flagged as mocks.

    Args:
        adapters: Pre-built adapters keyed by provider id (test seam).
        configs: Provider configurations keyed by provider id.
        decrypt_fn: Callable decrypting ``encrypted_api_key`` to a string/bytes.
        usage_callback: Sync or async callable receiving each :class:`UsageRecord`.
        default_timeout: Default HTTP timeout for built adapters.
        breaker: Optional pre-built circuit breaker (test seam).
        failure_threshold: Consecutive failures before a circuit opens.
        cooldown_s: Seconds an open circuit waits before allowing a probe.
        clock: Injectable monotonic clock for the default breaker.
    """

    ADAPTER_TYPES: dict[str, type[ProviderAdapter]] = {
        "openai_compatible": OpenAICompatibleAdapter,
        "opencode": OpenCodeAdapter,
        "openai": OpenAIAdapter,
        "anthropic": AnthropicAdapter,
        "gemini": GeminiAdapter,
        "mock": MockProvider,
    }

    #: Types the gateway builds from a config and that therefore require a
    #: credential to be present before the provider is considered enabled.
    CREDENTIAL_REQUIRED_TYPES = frozenset(
        {"openai_compatible", "opencode", "openai", "anthropic", "gemini"}
    )

    def __init__(
        self,
        *,
        adapters: Mapping[str, ProviderAdapter] | None = None,
        configs: Mapping[str, ProviderConfig | Mapping[str, Any]] | None = None,
        decrypt_fn: DecryptFn | None = None,
        usage_callback: UsageCallback | None = None,
        default_timeout: float = 30.0,
        breaker: CircuitBreaker | None = None,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._adapters: dict[str, ProviderAdapter] = dict(adapters or {})
        self._configs: dict[str, ProviderConfig] = {}
        self.decrypt_fn = decrypt_fn
        self.usage_callback = usage_callback
        self.default_timeout = float(default_timeout)
        self.breaker = breaker if breaker is not None else CircuitBreaker(
            failure_threshold=failure_threshold,
            cooldown_s=cooldown_s,
            clock=clock,
        )
        self.usage_records: list[UsageRecord] = []
        self.last_provider_id: str | None = None
        for provider_id, raw_config in (configs or {}).items():
            config = (
                raw_config
                if isinstance(raw_config, ProviderConfig)
                else ProviderConfig.from_mapping(provider_id, raw_config)
            )
            self.register_provider(config, injected=provider_id in self._adapters)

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

    def _has_credential(self, config: ProviderConfig, options: Mapping[str, Any]) -> bool:
        """Check credential presence only; never log or return the value."""
        try:
            return bool(self._resolve_api_key(config, dict(options)))
        except ProviderError:
            return False

    def register_provider(
        self, config: ProviderConfig, *, injected: bool = False
    ) -> None:
        """Register a config, disabling credential-requiring types without a key.

        ``injected=True`` means an already-built adapter supplies its own
        credential (used by tests and by direct API wiring); no config-level key
        is then required.
        """
        if not config.enabled:
            config.disabled_reason = "explicitly disabled by configuration"
        else:
            provider_type = config.type.strip().lower().replace("-", "_")
            needs_key = provider_type in self.CREDENTIAL_REQUIRED_TYPES and not injected
            if needs_key and not self._has_credential(config, config.options):
                config.enabled = False
                config.disabled_reason = (
                    f"missing credential for provider {config.provider_id!r}: "
                    "provide api_key, api_key_env, or encrypted_api_key"
                )
            else:
                config.disabled_reason = None
        self._configs[config.provider_id] = config

    def disabled_reason(self, provider_id: str) -> str | None:
        """Return the explicit reason a provider is disabled, if any."""
        config = self._configs.get(provider_id)
        return config.disabled_reason if config is not None else None

    def is_enabled(self, provider_id: str) -> bool:
        """Return whether a registered provider is eligible for calls."""
        config = self._configs.get(provider_id)
        return bool(config is not None and config.enabled and config.disabled_reason is None)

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
        config.disabled_reason = None if enabled else "explicitly disabled by configuration"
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
        provider_type = config.type.strip().lower().replace("-", "_")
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
        if provider_type in {"openai", "anthropic", "gemini"}:
            # Only pass kwargs the target adapter actually accepts; extra DB
            # options are configuration noise, not adapter arguments.
            allowed = {
                "timeout", "max_retries", "backoff_base", "allowed_hosts",
                "allow_private_hosts", "models_path", "max_tokens_cap",
            }
            if provider_type == "anthropic":
                allowed.add("anthropic_version")
            if provider_type == "gemini":
                allowed.add("api_key_env")
            kwargs = {key: value for key, value in options.items() if key in allowed}
            return adapter_cls(base_url=config.base_url, api_key=api_key, **kwargs)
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
        lock = get_model_lock()
        if lock is not None:
            lock_provider, lock_model = lock
            if lock_model is not None and request.model is not None:
                if str(lock_model).strip().casefold() != str(request.model).strip().casefold():
                    raise ModelLockViolation(
                        f"model lock violation: requested {request.model!r} != locked {lock_model!r}"
                    )
            if lock_provider is not None:
                chain = [str(lock_provider)]
            else:
                chain = self._fallback_chain(provider_id, fallback_provider_ids)
        else:
            chain = self._fallback_chain(provider_id, fallback_provider_ids)
        last_error: ProviderError | None = None
        skipped: list[str] = []
        for index, candidate_id in enumerate(chain):
            config = self._configs.get(candidate_id)
            if config is not None and not config.enabled:
                skipped.append(f"{candidate_id}: {config.disabled_reason or 'disabled'}")
                continue
            adapter = self.get_adapter(candidate_id)
            if adapter is None:
                skipped.append(f"{candidate_id}: unregistered")
                continue
            if not self.breaker.is_allowed(candidate_id):
                skipped.append(f"{candidate_id}: circuit open")
                continue
            if index > 0 and not await self._safe_health_check(adapter):
                self.breaker.record_failure(candidate_id)
                skipped.append(f"{candidate_id}: health check failed")
                continue
            try:
                response = await adapter.chat(request)
            except (ProviderTimeoutError, ProviderConnectionError) as exc:
                self.breaker.record_failure(candidate_id)
                last_error = exc
                continue
            except ProviderHTTPError as exc:
                self.breaker.record_failure(candidate_id)
                if 500 <= exc.status_code < 600:
                    last_error = exc
                    continue
                raise
            except ProviderError as exc:
                self.breaker.record_failure(candidate_id)
                raise
            self.breaker.record_success(candidate_id, latency_ms=response.latency_ms)
            self.last_provider_id = candidate_id
            await self._record_usage(candidate_id, request, response)
            return response
        if last_error is not None:
            raise ProviderError(
                f"All providers failed in fallback chain {chain!r}: {last_error}"
            ) from last_error
        detail = f" ({'; '.join(skipped)})" if skipped else ""
        raise ProviderError(f"No usable provider in fallback chain {chain!r}{detail}")

    async def list_models(self, provider_id: str) -> list[ProviderModel]:
        """Return models advertised by a single provider."""
        adapter = self.get_adapter(provider_id)
        if adapter is None:
            raise ProviderError(f"Unknown provider {provider_id!r}")
        return await adapter.list_models()

    async def health_check(self, provider_id: str) -> bool:
        """Check a single provider's health (open circuits report unhealthy)."""
        adapter = self.get_adapter(provider_id)
        if adapter is None or not self.is_enabled(provider_id):
            return False
        if not self.breaker.is_allowed(provider_id):
            return False
        healthy = await self._safe_health_check(adapter)
        # A health probe is an outcome too: release a claimed half-open probe
        # and keep consecutive-failure accounting consistent.
        if healthy:
            self.breaker.record_success(provider_id)
        else:
            self.breaker.record_failure(provider_id)
        return healthy

    def supports_image_generation(self, provider_id: str) -> bool:
        """Probe adapter capability (no network)."""
        adapter = self.get_adapter(provider_id)
        if adapter is None:
            return False
        fn = getattr(adapter, "supports_image_generation", None)
        if not callable(fn):
            return False
        try:
            return bool(fn())
        except Exception:
            return False

    async def generate_image(
        self,
        provider_id: str,
        prompt: Any,
        *,
        model: Any = None,
        size: Any = None,
    ) -> ImageResponse:
        """Generate an image via one provider, honoring the model lock."""
        lock = get_model_lock()
        lock_provider = None
        lock_model = None
        if lock is not None:
            lock_provider, lock_model = lock

        # Model lock violation check on model mismatch.
        if lock_model is not None and model is not None:
            if str(lock_model).strip().casefold() != str(model).strip().casefold():
                raise ModelLockViolation(
                    f"model lock violation: requested {model!r} != locked {lock_model!r}"
                )

        # When lock active, use locked provider only (no fallback).
        if lock_provider is not None:
            target_provider = str(lock_provider)
            # Locked provider lacks support -> explicit limitation, never fallback.
            if not self.supports_image_generation(target_provider):
                raise ProviderError(
                    f"provider {target_provider!r} does not support image generation "
                    f"(active model lock)"
                )
            if model is None and lock_model is not None:
                model = lock_model
            adapter = self.get_adapter(target_provider)
            if adapter is None:
                raise ProviderError(f"Unknown provider {target_provider!r}")
            if not adapter.supports_image_generation():
                raise ProviderError(
                    f"provider {target_provider!r} does not support image generation "
                    f"(active model lock)"
                )
            result = await self._invoke_adapter_image(adapter, prompt, model, size)
            if not isinstance(result, ImageResponse):
                raise ProviderError("adapter did not return an ImageResponse")
            return result

        # No lock: use requested provider (with fallback chain like chat).
        chain = self._fallback_chain(provider_id, None)
        last_error: ProviderError | None = None
        for candidate_id in chain:
            config = self._configs.get(candidate_id)
            if config is not None and not config.enabled:
                continue
            adapter = self.get_adapter(candidate_id)
            if adapter is None:
                continue
            if not self.supports_image_generation(candidate_id):
                continue
            try:
                result = await self._invoke_adapter_image(adapter, prompt, model, size)
            except ProviderError as exc:
                last_error = exc
                continue
            if not isinstance(result, ImageResponse):
                raise ProviderError("adapter did not return an ImageResponse")
            self.last_provider_id = candidate_id
            return result
        if last_error is not None:
            raise last_error
        # If no supporting provider, explicit error.
        if not self.supports_image_generation(provider_id):
            raise ProviderError(
                f"provider {provider_id!r} does not support image generation"
            )
        raise ProviderError(f"No usable provider in fallback chain {chain!r}")

    async def _invoke_adapter_image(self, adapter: Any, prompt: Any, model: Any, size: Any) -> Any:
        method = getattr(adapter, "generate_image", None)
        if not callable(method):
            raise ProviderError("image generation not supported")
        params = list(inspect.signature(method).parameters.values())
        names = [p.name for p in params]
        if "prompt" in names:
            kwargs: dict[str, Any] = {"prompt": prompt}
            if "model" in names:
                kwargs["model"] = model
            if "size" in names:
                kwargs["size"] = size
            return await method(**kwargs)
        if len(params) <= 1 or "request" in names:
            request = ImageRequest(prompt=prompt, model=model, size=size)
            return await method(request)
        # Fallback: positional prompt only.
        return await method(prompt)

    def is_mock(self, provider_id: str) -> bool:
        """Return True if the provider is a mock (never presented as real)."""
        adapter = self.get_adapter(provider_id)
        return bool(adapter is not None and getattr(adapter, "is_mock", False))
