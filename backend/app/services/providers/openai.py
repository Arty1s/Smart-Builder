"""First-party OpenAI adapter (thin layer over the OpenAI-compatible base).

Why Chat Completions, not the Responses API: our normalized :class:`ChatRequest`
already carries OpenAI Chat Completions primitives (``messages``, ``tools``,
``tool_calls``, ``stream`` deltas, ``usage.prompt_tokens``).  The Responses API
uses a different ``input``/``output`` item model and different tool-call
fields, so it would need a second translation layer without changing what the
orchestrator can express.  Chat Completions is a supported OpenAI endpoint and
is the wire shape that every OpenAI-compatible profile (OpenRouter, local
servers) also speaks, so one base implementation serves all of them.

The base class provides HTTP transport, 429 backoff, error normalization, SSE
parsing, usage mapping, model discovery and key redaction.  This module only
supplies first-party defaults and the credential source.  No model identifier
or price is hard-coded; ``request.model`` is passed through unchanged.

Credentials come from the constructor or ``OPENAI_API_KEY`` (env var name
configurable) and are only sent as a Bearer token by the base class.
"""

from __future__ import annotations

import os
from typing import Any

from .base import ProviderError
from .openai_compatible import DEFAULT_TIMEOUT, OpenAICompatibleAdapter

__all__ = [
    "OpenAIAdapter",
    "DEFAULT_OPENAI_BASE_URL",
    "OPENAI_API_KEY_ENV",
    "OPENAI_BASE_URL_ENV",
]

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
OPENAI_BASE_URL_ENV = "OPENAI_BASE_URL"


class OpenAIAdapter(OpenAICompatibleAdapter):
    """OpenAI first-party adapter using ``POST /v1/chat/completions``.

    Args:
        base_url: Explicit base URL; otherwise ``OPENAI_BASE_URL``, otherwise
            ``https://api.openai.com/v1``.
        api_key: Explicit key for injected test clients; otherwise read from
            ``api_key_env`` (``OPENAI_API_KEY`` by default).
        timeout: Per-request timeout in seconds.
        require_key: Fail fast with an explicit reason when no key exists.
        **kwargs: Passed to :class:`OpenAICompatibleAdapter` (max_retries,
            max_tokens_cap, models_path, allowed_hosts, client, sleep_fn, ...).
    """

    provider_type = "openai"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        api_key_env: str = OPENAI_API_KEY_ENV,
        timeout: float = DEFAULT_TIMEOUT,
        require_key: bool = False,
        **kwargs: Any,
    ) -> None:
        resolved_key = api_key if api_key is not None else os.getenv(api_key_env)
        if require_key and not resolved_key:
            raise ProviderError(
                f"OpenAI API key is missing: pass api_key or set {api_key_env}"
            )
        super().__init__(
            base_url=base_url or os.getenv(OPENAI_BASE_URL_ENV) or DEFAULT_OPENAI_BASE_URL,
            api_key=resolved_key,
            timeout=timeout,
            **kwargs,
        )
