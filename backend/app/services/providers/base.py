"""Provider adapter contracts shared by every backend implementation.

This module is intentionally dependency-free (only the standard library) so it
can be imported by tests and by tooling without a database, HTTP client, or any
provider SDK.  Secrets are never logged: use :func:`redact` when rendering any
diagnostic that could contain a credential.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ChatRequest",
    "ChatResponse",
    "ProviderModel",
    "UsageRecord",
    "ImageResponse",
    "ImageRequest",
    "ProviderAdapter",
    "ProviderError",
    "ProviderTimeoutError",
    "ProviderConnectionError",
    "ProviderHTTPError",
    "ProviderRateLimitError",
    "ProviderBudgetError",
    "ProviderContentFilteredError",
    "ModelLockViolation",
    "redact",
]


def redact(value: str | None) -> str:
    """Return a log-safe representation of a secret.

    Args:
        value: A credential (API key, token, password) or ``None``.

    Returns:
        ``"<unset>"`` when no credential exists, otherwise ``"***"``.
        The original value is never included in the result.
    """
    return "<unset>" if not value else "***"


@dataclass
class ChatRequest:
    """Provider-agnostic chat completion request.

    ``messages`` and ``tools`` are plain JSON-compatible dictionaries so the
    caller controls the exact wire shape; adapters pass them through unchanged.
    """

    messages: list[dict[str, Any]]
    model: str
    tools: list[dict[str, Any]] | None = None
    stream: bool = False
    max_tokens: int | None = None
    temperature: float | None = None


@dataclass
class ChatResponse:
    """Normalized chat completion response, including measured usage.

    ``tool_calls`` mirrors the OpenAI wire shape when present.  ``is_mock`` is
    propagated by mock implementations so results are never presented as real.
    """

    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    latency_ms: float = 0.0
    #: Measured USD cost reported by the provider, when it publishes one.
    #: ``None`` means "not reported", never "free".
    cost_usd: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    tool_calls: list[dict[str, Any]] | None = None
    is_mock: bool = False


@dataclass(frozen=True)
class ProviderModel:
    """A model as advertised by a provider's ``/models`` endpoint.

    Fields whose value the provider did not publish stay ``None``.  Adapters
    must not infer or invent context windows, capabilities, or prices.
    """

    #: Canonical identifier used on the wire (the ``/models`` ``id``).
    id: str
    #: Explicit wire identifier.  Defaults to ``id`` for adapters that do not
    #: distinguish the two; OpenCode sets it from ``/models`` only.
    api_id: str | None = None
    #: CLI-side alias (e.g. ``opencode/<model-id>``).  ``None`` unless the
    #: provider explicitly advertises one -- never derived from ``api_id``.
    cli_alias: str | None = None
    name: str | None = None
    provider_id: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    supports_tools: bool | None = None
    supports_streaming: bool | None = None
    capabilities: tuple[str, ...] = ()
    pricing: dict[str, float] | None = None
    version: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    is_mock: bool = False


@dataclass(frozen=True)
class ImageResponse:
    """Result of an image generation call.

    ``data`` holds the raw image bytes; ``content_type`` is the MIME type
    reported by the provider (never fabricated).  ``model`` and
    ``provider_id`` record which adapter produced the bytes.
    """

    data: bytes
    content_type: str
    model: str
    provider_id: str


class ImageRequest:
    """Lightweight request payload for image generation.

    Carries the prompt plus optional model/size hints.  Behaves like a
    mapping and a string (the prompt) so adapters can consume it either way.
    """

    def __init__(self, prompt: Any = None, model: Any = None, size: Any = None) -> None:
        self.prompt = prompt
        self.model = model
        self.size = size
        self._data = {"prompt": prompt, "model": model, "size": size}

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __contains__(self, key: object) -> bool:
        return key in self._data

    def __str__(self) -> str:
        return "" if self.prompt is None else str(self.prompt)

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, str):
            return str(self.prompt) == other
        return super().__eq__(other)

    def keys(self):
        return self._data.keys()

    def values(self):
        return self._data.values()

    def items(self):
        return self._data.items()


@dataclass(frozen=True)
class UsageRecord:
    """Token consumption emitted by the gateway after a successful chat call."""

    provider_id: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    latency_ms: float
    is_mock: bool = False


class ProviderError(RuntimeError):
    """Base class for all provider failures (safe to log: no secrets)."""


class ProviderTimeoutError(ProviderError):
    """A provider request exceeded its configured timeout."""


class ProviderConnectionError(ProviderError):
    """The provider could not be reached (DNS, refused connection, etc.)."""


class ProviderHTTPError(ProviderError):
    """A provider returned a non-success HTTP status.

    Args:
        status_code: HTTP status returned by the provider.
        message: Short, sanitized diagnostic (never includes credentials).
    """

    def __init__(self, status_code: int, message: str = "Provider HTTP error") -> None:
        self.status_code = status_code
        super().__init__(f"{message} (status={status_code})")


class ProviderRateLimitError(ProviderHTTPError):
    """HTTP 429 after all adapter-side retries were exhausted."""

    def __init__(self, message: str = "Provider rate limit", retry_after: float | None = None) -> None:
        super().__init__(429, message)
        self.retry_after = retry_after


class ProviderBudgetError(ProviderError):
    """A configured spend cap would be exceeded; no credential in the message."""


class ProviderContentFilteredError(ProviderError):
    """A provider blocked or filtered content (e.g. Gemini safety block).

    The provider's reason code is safe to include; prompt text and credentials
    are never part of the message.
    """


class ModelLockViolation(ProviderError):
    """Raised when a chat request violates an active model lock."""


class ProviderAdapter(ABC):
    """Abstract provider adapter.

    Implementations must be async, must return measured token usage on every
    chat call, and must never log or expose credentials in ``repr`` output.
    """

    provider_type: str = "unknown"
    is_mock: bool = False

    @abstractmethod
    async def list_models(self) -> list[ProviderModel]:
        """Return models advertised by the provider. Unknown fields stay None."""

    @abstractmethod
    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Execute a chat completion and return content plus measured usage."""

    @abstractmethod
    async def health_check(self) -> bool:
        """Return ``True`` when the provider is reachable and usable."""

    def supports_image_generation(self) -> bool:
        """Return ``True`` when this adapter can generate images.

        Defaults to ``False``; adapters opt in by overriding.
        """
        return False

    async def generate_image(self, request: Any) -> "ImageResponse":
        """Generate an image.  Default raises ``ProviderError``."""
        raise ProviderError("image generation not supported")

    def __repr__(self) -> str:
        return f"<{type(self).__name__} provider_type={self.provider_type!r} is_mock={self.is_mock}>"
