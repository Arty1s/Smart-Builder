"""OpenCode-specific configuration over the OpenAI-compatible transport.

OpenCode can participate in two independent ways:

* ``cli_orchestration`` -- the OpenCode CLI is used as an orchestration backend.
* ``inference_api`` -- the OpenAI-compatible HTTP inference API is used for
  chat completions.

This module only *adapts* the HTTP inference API.  No model identifiers are
hard-coded, no credential is ever logged, and CLI identifiers are never assumed
to equal API identifiers: both are preserved explicitly when advertised.

Configuration comes from the environment only for the real-provider path:
``OPENCODE_BASE_URL``, ``OPENCODE_API_KEY``, ``OPENCODE_TIMEOUT_S`` and
``OPENCODE_MAX_BUDGET_USD`` (default ``0.50`` USD).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import urlsplit

from .base import (
    ChatRequest,
    ChatResponse,
    ProviderBudgetError,
    ProviderError,
    ProviderModel,
    redact,
)
from .openai_compatible import DEFAULT_TIMEOUT, OpenAICompatibleAdapter

__all__ = [
    "OpenCodeAdapter",
    "OpenCodeEnvConfig",
    "DiscoveredCapability",
    "BLOCKER_MESSAGE",
    "DEFAULT_OPENCODE_BASE_URL",
    "DEFAULT_OPENCODE_TIMEOUT_S",
    "DEFAULT_MAX_BUDGET_USD",
    "DEFAULT_MAX_TOKENS",
    "OPENCODE_BASE_URL_ENV",
    "OPENCODE_API_KEY_ENV",
    "OPENCODE_TIMEOUT_S_ENV",
    "OPENCODE_MAX_BUDGET_USD_ENV",
    "read_env_config",
    "env_blockers",
    "map_models_entry",
]

OPENCODE_BASE_URL_ENV = "OPENCODE_BASE_URL"
OPENCODE_API_KEY_ENV = "OPENCODE_API_KEY"
OPENCODE_TIMEOUT_S_ENV = "OPENCODE_TIMEOUT_S"
OPENCODE_MAX_BUDGET_USD_ENV = "OPENCODE_MAX_BUDGET_USD"

#: Official documented Chat Completions base URL.  This is a public endpoint,
#: never a credential and never a model identifier.
DEFAULT_OPENCODE_BASE_URL = "https://opencode.ai/inference/openai/v1"
DEFAULT_OPENCODE_TIMEOUT_S = DEFAULT_TIMEOUT
DEFAULT_MAX_BUDGET_USD = 0.50
DEFAULT_MAX_TOKENS = 256

BLOCKER_MESSAGE = (
    "BLOCKER: OPENCODE_API_KEY is absent. An account owner must create a "
    "personal or service-account key in https://opencode.ai/console (Models > "
    "Read for /models), fund paid models or a Go subscription, and export it "
    "as OPENCODE_API_KEY. No real inference is attempted until then."
)


@dataclass(frozen=True)
class OpenCodeEnvConfig:
    """Environment-only configuration; ``repr`` never includes the key."""

    base_url: str
    api_key: str | None
    timeout_s: float
    max_budget_usd: float
    models_path: str

    def __repr__(self) -> str:
        return (
            f"<OpenCodeEnvConfig base_url={self.base_url!r} "
            f"api_key={redact(self.api_key)} timeout_s={self.timeout_s!r} "
            f"max_budget_usd={self.max_budget_usd!r} models_path={self.models_path!r}>"
        )


@dataclass(frozen=True)
class DiscoveredCapability:
    """Facts observed in one ``/models`` entry, mapped to registry fields.

    ``cli_alias`` is ``None`` unless the provider explicitly advertised it;
    ``supports_streaming`` is ``None`` unless explicitly advertised.  Unknown
    values are never inferred from a model name or from another field.
    """

    api_id: str
    cli_alias: str | None = None
    name: str | None = None
    model_type: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    supports_tools: bool | None = None
    supports_streaming: bool | None = None
    supports_vision: bool | None = None
    capabilities: tuple[str, ...] = ()
    pricing: dict[str, float] | None = None
    protocols: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)

    def to_provider_model(self) -> ProviderModel:
        """Convert to the gateway's provider-agnostic model contract."""
        raw = dict(self.raw)
        raw["api_id"] = self.api_id
        raw["cli_alias"] = self.cli_alias
        return ProviderModel(
            id=self.api_id,
            api_id=self.api_id,
            cli_alias=self.cli_alias,
            name=self.name,
            context_window=self.context_window,
            max_output_tokens=self.max_output_tokens,
            supports_tools=self.supports_tools,
            supports_streaming=self.supports_streaming,
            capabilities=self.capabilities,
            pricing=dict(self.pricing) if self.pricing is not None else None,
            raw=raw,
        )

    def to_registry_fields(self, provider_id: str) -> dict[str, Any]:
        """Return the registry-facing fields for this observed model.

        Newly discovered rows stay unverified and disabled.  ``api_id`` and
        ``cli_alias`` are returned explicitly so a schema/registry owner can
        persist them; this adapter does not assume a column exists.
        """
        return {
            "provider_id": provider_id,
            "model_id": self.api_id,
            "name": self.name or self.api_id,
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "supports_tools": self.supports_tools,
            "supports_streaming": self.supports_streaming,
            "supports_vision": self.supports_vision,
            "capabilities": list(self.capabilities),
            "pricing": dict(self.pricing) if self.pricing is not None else None,
            "verified": False,
            "enabled": False,
            "source": "discovery",
            "api_id": self.api_id,
            "cli_alias": self.cli_alias,
        }


def _env_float(name: str, default: float, *, minimum: float, maximum: float | None = None) -> float:
    """Parse an optional numeric env var without ever echoing its value."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return float(default)
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if value != value or value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{name} is outside the supported range")
    return value


def _normalize_base_url(base_url: str) -> str:
    """Accept a version base URL; strip a mistakenly pasted full endpoint."""
    cleaned = base_url.strip().rstrip("/")
    suffix = "/chat/completions"
    if cleaned.lower().endswith(suffix):
        cleaned = cleaned[: -len(suffix)]
    return cleaned


def _default_models_path(base_url: str) -> str:
    """Use the documented list endpoint for opencode.ai, else relative /models.

    Chat Completions lives at ``/inference/openai/v1/chat/completions`` while
    the documented list lives at ``/inference/v1/models``; assuming they share
    a prefix would silently query a non-existent path.
    """
    parsed = urlsplit(base_url)
    host = (parsed.hostname or "").lower()
    if host in {"opencode.ai", "www.opencode.ai"} and parsed.path.startswith("/inference/"):
        return f"{parsed.scheme}://{parsed.netloc}/inference/v1/models"
    return "/models"


def read_env_config() -> OpenCodeEnvConfig:
    """Build environment-only configuration (never writes or logs the key)."""
    base_url = _normalize_base_url(
        os.getenv(OPENCODE_BASE_URL_ENV) or DEFAULT_OPENCODE_BASE_URL
    )
    return OpenCodeEnvConfig(
        base_url=base_url,
        api_key=os.getenv(OPENCODE_API_KEY_ENV) or None,
        timeout_s=_env_float(
            OPENCODE_TIMEOUT_S_ENV, DEFAULT_OPENCODE_TIMEOUT_S, minimum=0.1, maximum=600.0
        ),
        max_budget_usd=_env_float(
            OPENCODE_MAX_BUDGET_USD_ENV, DEFAULT_MAX_BUDGET_USD, minimum=0.0
        ),
        models_path=_default_models_path(base_url),
    )


def env_blockers() -> tuple[str, ...]:
    """Return human-readable missing prerequisites (no secret values)."""
    missing: list[str] = []
    if not os.getenv(OPENCODE_API_KEY_ENV):
        missing.append(BLOCKER_MESSAGE)
    return tuple(missing)


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and result not in (float("inf"), float("-inf")) else None


def _as_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _first_present(mapping: Mapping[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        if name in mapping:
            return mapping[name]
    return None


def _cli_alias(entry: Mapping[str, Any]) -> str | None:
    """Read an explicitly advertised CLI alias; never synthesize one."""
    for key in ("cli_alias", "cli_id", "cli_model", "opencode_model"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    aliases = entry.get("aliases")
    if isinstance(aliases, Mapping):
        for key in ("cli", "opencode", "cli_alias"):
            value = aliases.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _pricing(cost: Any) -> dict[str, float] | None:
    """Map the documented ``cost.text`` shape to USD per 1M tokens."""
    if not isinstance(cost, Mapping) or not isinstance(cost.get("text"), Mapping):
        return None
    text = cost["text"]

    def at(*path: str) -> float | None:
        node: Any = text
        for key in path:
            if not isinstance(node, Mapping):
                return None
            node = node.get(key)
        return _as_float(node)

    prices: dict[str, float] = {}
    for key, path in (
        ("input", ("input", "price")),
        ("output", ("output", "price")),
        ("cache_read", ("input", "cache", "read")),
        ("cache_write", ("input", "cache", "write")),
    ):
        value = at(*path)
        if value is not None:
            prices[key] = value
    return prices or None


def map_models_entry(entry: Mapping[str, Any]) -> DiscoveredCapability | None:
    """Map one ``/models`` entry to measured capability fields.

    Pure function (no I/O) so the mapping can be verified without a key.  A
    field absent from the provider response stays ``None``; in particular a
    CLI alias is not manufactured from the API id.
    """
    if not isinstance(entry, Mapping):
        return None
    api_id = entry.get("id") or entry.get("model_id")
    if not isinstance(api_id, str) or not api_id.strip():
        return None
    api_id = api_id.strip()

    limit = entry.get("limit") if isinstance(entry.get("limit"), Mapping) else {}
    context_window = _as_int(_first_present(limit, ("context", "context_window")))
    if context_window is None:
        context_window = _as_int(_first_present(entry, ("context_window", "context_length")))
    max_output = _as_int(_first_present(limit, ("output", "max_output_tokens")))
    if max_output is None:
        max_output = _as_int(entry.get("max_output_tokens"))

    raw_caps = entry.get("capabilities")
    supports_tools: bool | None = None
    capability_names: list[str] = []
    if isinstance(raw_caps, Mapping):
        tools_spec = raw_caps.get("tools")
        if isinstance(tools_spec, Mapping):
            supports_tools = _as_bool(tools_spec.get("supported"))
        elif isinstance(tools_spec, bool):
            supports_tools = tools_spec
        for name, spec in raw_caps.items():
            supported = spec.get("supported") if isinstance(spec, Mapping) else spec
            if supported is True and str(name).strip():
                capability_names.append(str(name).strip())
    elif isinstance(raw_caps, (list, tuple, set)):
        capability_names = [str(name).strip() for name in raw_caps if str(name).strip()]
    if supports_tools is None:
        supports_tools = _as_bool(
            _first_present(entry, ("supports_tools", "tool_support", "supports_tool_calls"))
        )
        if supports_tools is None and "tools" in capability_names:
            supports_tools = True

    supports_streaming = _as_bool(
        _first_present(entry, ("supports_streaming", "streaming_supported"))
    )

    supports_vision: bool | None = None
    modalities = entry.get("modalities")
    if isinstance(modalities, Mapping) and isinstance(modalities.get("input"), (list, tuple)):
        supports_vision = any(
            str(item).lower().startswith("image/") for item in modalities["input"]
        )

    model_type = entry.get("type") if isinstance(entry.get("type"), str) else None
    if model_type and model_type.strip():
        capability_names.append(model_type.strip().lower())
    capabilities = tuple(dict.fromkeys(capability_names))

    api = entry.get("api")
    protocols = tuple(api.keys()) if isinstance(api, Mapping) else ()
    name = entry.get("name") if isinstance(entry.get("name"), str) else None

    return DiscoveredCapability(
        api_id=api_id,
        cli_alias=_cli_alias(entry),
        name=name,
        model_type=model_type,
        context_window=context_window,
        max_output_tokens=max_output,
        supports_tools=supports_tools,
        supports_streaming=supports_streaming,
        supports_vision=supports_vision,
        capabilities=capabilities,
        pricing=_pricing(entry.get("cost")),
        protocols=tuple(str(protocol) for protocol in protocols),
        raw=dict(entry),
    )


class OpenCodeAdapter(OpenAICompatibleAdapter):
    """OpenAI-compatible adapter configured for an OpenCode deployment.

    Args:
        base_url: Explicit base URL (highest precedence), else
            ``OPENCODE_BASE_URL``, else the documented public endpoint.
        api_key: Explicit key for injected test clients; when omitted the key
            is read from ``OPENCODE_API_KEY`` and never from source.
        timeout: Per-request timeout, else ``OPENCODE_TIMEOUT_S``.
        max_budget_usd: Spend cap, else ``OPENCODE_MAX_BUDGET_USD`` (0.50).
        models_path: Explicit ``/models`` path/absolute URL; otherwise derived
            from ``base_url`` so the documented list endpoint is used.
        max_tokens_cap: Upper bound for every request (default 256).
        require_key: Fail fast with the exact BLOCKER message when no key.
    """

    provider_type = "opencode"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        models_path: str | None = None,
        max_budget_usd: float | None = None,
        max_tokens_cap: int | None = None,
        cli_orchestration: bool = True,
        inference_api: bool = True,
        require_key: bool = False,
        **kwargs: Any,
    ) -> None:
        resolved_base = _normalize_base_url(
            base_url or os.getenv(OPENCODE_BASE_URL_ENV) or DEFAULT_OPENCODE_BASE_URL
        )
        resolved_timeout = (
            float(timeout)
            if timeout is not None
            else _env_float(
                OPENCODE_TIMEOUT_S_ENV, DEFAULT_OPENCODE_TIMEOUT_S, minimum=0.1, maximum=600.0
            )
        )
        if resolved_timeout <= 0:
            raise ValueError("timeout must be > 0")
        resolved_budget = (
            float(max_budget_usd)
            if max_budget_usd is not None
            else _env_float(
                OPENCODE_MAX_BUDGET_USD_ENV, DEFAULT_MAX_BUDGET_USD, minimum=0.0
            )
        )
        resolved_key = api_key if api_key is not None else os.getenv(OPENCODE_API_KEY_ENV)
        if require_key and not resolved_key:
            raise ProviderError(BLOCKER_MESSAGE)

        super().__init__(
            base_url=resolved_base,
            api_key=resolved_key,
            timeout=resolved_timeout,
            models_path=models_path or _default_models_path(resolved_base),
            max_tokens_cap=DEFAULT_MAX_TOKENS if max_tokens_cap is None else max_tokens_cap,
            **kwargs,
        )
        self.max_budget_usd = float(resolved_budget)
        self._spent_usd = 0.0
        self.cli_orchestration = bool(cli_orchestration)
        self.inference_api = bool(inference_api)

    @classmethod
    def from_env(
        cls,
        *,
        require_key: bool = True,
        client: Any = None,
        sleep_fn: Any = None,
    ) -> "OpenCodeAdapter":
        """Build the real provider from environment variables only."""
        config = read_env_config()
        if require_key and not config.api_key:
            raise ProviderError(BLOCKER_MESSAGE)
        extras: dict[str, Any] = {}
        if client is not None:
            extras["client"] = client
        if sleep_fn is not None:
            extras["sleep_fn"] = sleep_fn
        return cls(
            base_url=config.base_url,
            api_key=config.api_key,
            timeout=config.timeout_s,
            models_path=config.models_path,
            max_budget_usd=config.max_budget_usd,
            require_key=require_key,
            **extras,
        )

    @property
    def supports_cli_orchestration(self) -> bool:
        """Whether this adapter may be used for CLI-based orchestration."""
        return self.cli_orchestration

    @property
    def supports_inference_api(self) -> bool:
        """Whether this adapter may be used for HTTP chat inference."""
        return self.inference_api

    @property
    def spent_usd(self) -> float:
        """Reported spend accumulated by this adapter instance."""
        return self._spent_usd

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Run a capped chat completion only when the inference API is enabled."""
        if not self.inference_api:
            raise ProviderError("OpenCode inference API is disabled for this provider")
        if not self._api_key:
            raise ProviderError(BLOCKER_MESSAGE)
        if self._spent_usd >= self.max_budget_usd:
            raise ProviderBudgetError(
                f"OpenCode spend cap of ${self.max_budget_usd:.2f} already reached "
                f"(reported ${self._spent_usd:.4f})"
            )
        response = await super().chat(request)
        reported = response.cost_usd
        if reported is not None and reported > 0:
            self._spent_usd += reported
        return response

    async def discover_capabilities(self) -> list[DiscoveredCapability]:
        """GET ``/models`` and map entries to registry-facing capability fields."""
        data = await self._request_json("GET", self.models_path, timeout=min(self.timeout, 10.0))
        items = data.get("data")
        if not isinstance(items, list):
            raise ProviderError("Provider /models response has no 'data' list")
        discovered: list[DiscoveredCapability] = []
        for item in items:
            capability = map_models_entry(item)
            if capability is not None:
                discovered.append(capability)
        return discovered

    async def list_models(self) -> list[ProviderModel]:
        """Return discovered models with explicit API/CLI identifiers."""
        return [capability.to_provider_model() for capability in await self.discover_capabilities()]

    async def health_check(self) -> bool:
        """Report healthy only if the inference API is enabled and reachable."""
        if not self.inference_api:
            return False
        return await super().health_check()

    @classmethod
    def from_config(cls, config: Mapping[str, Any], **kwargs: Any) -> "OpenCodeAdapter":
        """Build an adapter from a config mapping (DB/API path, not required)."""
        options = dict(config.get("options") or {})
        options.update(kwargs)
        return cls(
            base_url=config.get("base_url"),
            api_key=config.get("api_key"),
            cli_orchestration=bool(config.get("cli_orchestration", options.pop("cli_orchestration", True))),
            inference_api=bool(config.get("inference_api", options.pop("inference_api", True))),
            models_path=options.pop("models_path", None),
            max_budget_usd=options.pop("max_budget_usd", None),
            max_tokens_cap=options.pop("max_tokens_cap", None),
            require_key=bool(options.pop("require_key", False)),
            **options,
        )

    def __repr__(self) -> str:
        # Deliberately omit the API key; redact() documents the policy.
        return (
            f"<OpenCodeAdapter base_url={self.base_url!r} "
            f"api_key={redact(self._api_key)} models_path={self.models_path!r} "
            f"max_budget_usd={self.max_budget_usd!r} "
            f"cli_orchestration={self.cli_orchestration} "
            f"inference_api={self.inference_api} is_mock={self.is_mock}>"
        )
