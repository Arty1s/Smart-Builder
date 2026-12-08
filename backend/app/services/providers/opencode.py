"""OpenCode-specific configuration over the OpenAI-compatible transport.

OpenCode can participate in two distinct ways, controlled by independent
flags:

* ``cli_orchestration`` -- OpenCode CLI is used as an orchestration backend.
* ``inference_api`` -- the OpenAI-compatible HTTP inference API is available.

No model identifiers are hard-coded here: models always come from provider
configuration, the request, or the provider's ``/models`` endpoint.
"""

from __future__ import annotations

import os
from typing import Any, Mapping

from .base import ChatRequest, ChatResponse, ProviderError
from .openai_compatible import OpenAICompatibleAdapter

__all__ = ["OpenCodeAdapter", "DEFAULT_OPENCODE_BASE_URL", "OPENCODE_BASE_URL_ENV"]

OPENCODE_BASE_URL_ENV = "OPENCODE_BASE_URL"
DEFAULT_OPENCODE_BASE_URL = "https://api.opencode.example/v1"


class OpenCodeAdapter(OpenAICompatibleAdapter):
    """OpenAI-compatible adapter configured for an OpenCode deployment.

    The base URL defaults to ``OPENCODE_BASE_URL`` from the environment and
    falls back to a harmless documentation-domain default.  Production
    deployments should set the environment variable or pass ``base_url``.

    Args:
        base_url: Optional explicit base URL (highest precedence).
        api_key: Optional API key passed in by the caller; no secret is stored
            in source or read from a hard-coded environment variable name other
            than the documented ``OPENCODE_BASE_URL`` (which is not a secret).
        cli_orchestration: Whether OpenCode CLI orchestration is enabled.
        inference_api: Whether the HTTP inference API is enabled.  When
            ``False``, :meth:`chat` fails fast instead of calling an endpoint
            that the deployment does not expose.
        **kwargs: Forwarded to :class:`OpenAICompatibleAdapter` (timeout,
            retries, client injection, host allowlists, etc.).
    """

    provider_type = "opencode"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        cli_orchestration: bool = True,
        inference_api: bool = True,
        **kwargs: Any,
    ) -> None:
        resolved_base = base_url or os.getenv(OPENCODE_BASE_URL_ENV) or DEFAULT_OPENCODE_BASE_URL
        super().__init__(base_url=resolved_base, api_key=api_key, **kwargs)
        self.cli_orchestration = bool(cli_orchestration)
        self.inference_api = bool(inference_api)

    @property
    def supports_cli_orchestration(self) -> bool:
        """Whether this adapter may be used for CLI-based orchestration."""
        return self.cli_orchestration

    @property
    def supports_inference_api(self) -> bool:
        """Whether this adapter may be used for HTTP chat inference."""
        return self.inference_api

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Run a chat completion only when the inference API flag is enabled."""
        if not self.inference_api:
            raise ProviderError("OpenCode inference API is disabled for this provider")
        return await super().chat(request)

    async def health_check(self) -> bool:
        """Report healthy only if the inference API is enabled and reachable."""
        if not self.inference_api:
            return False
        return await super().health_check()

    @classmethod
    def from_config(cls, config: Mapping[str, Any], **kwargs: Any) -> "OpenCodeAdapter":
        """Build an adapter from a provider config mapping.

        Recognized keys: ``base_url``, ``cli_orchestration``, ``inference_api``,
        and any keyword accepted by :class:`OpenAICompatibleAdapter`.
        """
        options = dict(config.get("options") or {})
        options.update(kwargs)
        return cls(
            base_url=config.get("base_url"),
            api_key=config.get("api_key"),
            cli_orchestration=bool(config.get("cli_orchestration", options.pop("cli_orchestration", True))),
            inference_api=bool(config.get("inference_api", options.pop("inference_api", True))),
            **options,
        )

    def __repr__(self) -> str:
        return (
            f"<OpenCodeAdapter base_url={self.base_url!r} "
            f"cli_orchestration={self.cli_orchestration} "
            f"inference_api={self.inference_api} is_mock={self.is_mock}>"
        )
