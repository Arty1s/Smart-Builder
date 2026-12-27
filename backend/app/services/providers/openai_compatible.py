"""HTTP adapter for OpenAI-compatible provider endpoints (httpx only).

Security notes
--------------
* ``base_url`` is validated to be an absolute ``http``/``https`` URL with no
  embedded credentials (a basic SSRF guard).  Deployments should additionally
  pass ``allowed_hosts`` or ``allow_private_hosts=False`` when talking to
  untrusted provider configuration.
* Redirects are not followed, and API keys are only ever placed in request
  headers.  They are never logged, returned in ``repr``, or included in errors.
"""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from ipaddress import ip_address
from typing import Any, AsyncIterator, Awaitable, Callable, Mapping, Sequence
from urllib.parse import urlsplit

import httpx

from .base import (
    ChatRequest,
    ChatResponse,
    ProviderAdapter,
    ProviderConnectionError,
    ProviderError,
    ProviderHTTPError,
    ProviderModel,
    ProviderRateLimitError,
    ProviderTimeoutError,
    redact,
)
from ..provider_signals import note_paid_success, note_response

__all__ = ["OpenAICompatibleAdapter", "validate_base_url"]

DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_BASE = 0.5
_PRIVATE_SUFFIXES = (".local", ".localhost", ".internal", ".home.arpa")


def _is_private_host(host: str) -> bool:
    """Best-effort check for a literal/obvious private hostname (no DNS call)."""
    try:
        address = ip_address(host)
        return bool(address.is_private or address.is_loopback or address.is_link_local)
    except ValueError:
        lowered = host.lower()
        return lowered == "localhost" or lowered.endswith(_PRIVATE_SUFFIXES)


def validate_base_url(
    base_url: str,
    *,
    allowed_hosts: Sequence[str] | None = None,
    allow_private_hosts: bool = True,
) -> str:
    """Validate and normalize a provider base URL.

    Args:
        base_url: Absolute provider endpoint, e.g. ``https://api.example/v1``.
        allowed_hosts: Optional hostname allowlist (SSRF hardening).
        allow_private_hosts: Set ``False`` to reject loopback/private hosts.

    Returns:
        The URL without a trailing slash.

    Raises:
        ValueError: If the scheme is not http/https, the host is missing,
            credentials are embedded, or a host restriction is violated.
    """
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("base_url must be a non-empty string")
    parsed = urlsplit(base_url.strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError("base_url must use http or https (SSRF guard)")
    if not parsed.hostname:
        raise ValueError("base_url must include a host")
    if parsed.username or parsed.password:
        raise ValueError("base_url must not embed credentials")
    host = parsed.hostname.lower()
    if allowed_hosts is not None and host not in {h.lower() for h in allowed_hosts}:
        raise ValueError(f"base_url host {host!r} is not in allowed_hosts")
    if not allow_private_hosts and _is_private_host(host):
        raise ValueError(f"base_url host {host!r} is private or local")
    return base_url.strip().rstrip("/")


def _first_present(mapping: Mapping[str, Any], names: Sequence[str]) -> Any:
    """Return the first *present* (even if None) value among ``names``."""
    for name in names:
        if name in mapping:
            return mapping[name]
    return None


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


class OpenAICompatibleAdapter(ProviderAdapter):
    """Adapter for any provider exposing ``/chat/completions`` and ``/models``.

    Args:
        base_url: Validated absolute base URL (scheme must be http/https).
        api_key: Bearer token supplied as a parameter or from the environment
            by the caller.  Never logged or serialized.
        timeout: Per-request timeout in seconds.
        max_retries: Maximum attempts for HTTP 429 responses (default 3).
        backoff_base: Base delay in seconds for exponential 429 backoff.
        allowed_hosts: Optional SSRF hostname allowlist.
        allow_private_hosts: Whether loopback/private hosts are accepted.
        models_path: Path passed to ``GET /models`` (or an absolute http(s)
            URL when a deployment publishes the list on another origin/path).
        max_tokens_cap: Hard upper bound applied to every chat request.
        client: Optional injected ``httpx.AsyncClient`` (useful in tests).
        sleep_fn: Optional async sleep callable (useful in tests).
    """

    provider_type = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        allowed_hosts: Sequence[str] | None = None,
        allow_private_hosts: bool = True,
        models_path: str = "/models",
        max_tokens_cap: int | None = None,
        client: httpx.AsyncClient | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self.base_url = validate_base_url(
            base_url,
            allowed_hosts=allowed_hosts,
            allow_private_hosts=allow_private_hosts,
        )
        self._api_key = api_key
        self.timeout = float(timeout)
        self.max_retries = max(1, int(max_retries))
        self.backoff_base = float(backoff_base)
        self._allowed_hosts = tuple(allowed_hosts) if allowed_hosts else None
        self._allow_private_hosts = allow_private_hosts
        # An absolute URL is only accepted for a path explicitly configured by
        # the caller; base_url itself is always validated above.
        self.models_path = validate_base_url(models_path) if models_path.lower().startswith(("http://", "https://")) else models_path
        self.max_tokens_cap = _as_int(max_tokens_cap)
        if self.max_tokens_cap is not None and self.max_tokens_cap < 1:
            raise ValueError("max_tokens_cap must be >= 1")
        self._injected_client = client
        self._sleep = sleep_fn or asyncio.sleep

    def _url(self, path: str) -> str:
        if path.lower().startswith(("http://", "https://")):
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._injected_client is not None:
            yield self._injected_client
            return
        async with httpx.AsyncClient(follow_redirects=False) as client:
            yield client

    async def _backoff(self, attempt: int, retry_after: str | None) -> None:
        """Wait before a 429 retry, honoring a numeric Retry-After header."""
        delay = self.backoff_base * (2 ** max(0, attempt - 1))
        if retry_after:
            try:
                delay = max(delay, float(retry_after))
            except ValueError:
                try:
                    when = parsedate_to_datetime(retry_after)
                    now = datetime.now(timezone.utc)
                    delay = max(delay, max(0.0, (when - now).total_seconds()))
                except (TypeError, ValueError):
                    pass
        await self._sleep(min(delay, 60.0))

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        """Map HTTP errors to provider errors; response bodies are never logged."""
        status = response.status_code
        if status < 400:
            return
        note_response(response)
        if status == 429:
            retry_after: float | None = None
            header = response.headers.get("retry-after")
            if header:
                try:
                    retry_after = float(header)
                except ValueError:
                    retry_after = None
            raise ProviderRateLimitError(retry_after=retry_after)
        if status == 408 or status == 504:
            raise ProviderTimeoutError(f"Provider returned HTTP {status}")
        raise ProviderHTTPError(status, f"Provider returned HTTP {status}")

    async def _request_json(
        self,
        method: str,
        path: str,
        payload: Mapping[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Perform a JSON request with bounded 429 retry and error mapping."""
        url = self._url(path)
        request_timeout = self.timeout if timeout is None else float(timeout)
        for attempt in range(1, self.max_retries + 1):
            try:
                async with self._client() as client:
                    response = await client.request(
                        method,
                        url,
                        json=dict(payload) if payload is not None else None,
                        headers=self._headers(),
                        timeout=request_timeout,
                    )
            except httpx.TimeoutException as exc:
                raise ProviderTimeoutError("Provider request timed out") from exc
            except httpx.RequestError as exc:
                raise ProviderConnectionError("Provider connection failed") from exc
            if response.status_code == 429 and attempt < self.max_retries:
                await self._backoff(attempt, response.headers.get("retry-after"))
                continue
            self._raise_for_status(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise ProviderError("Provider returned invalid JSON") from exc
            if not isinstance(data, dict):
                raise ProviderError("Provider returned a non-object JSON body")
            return data
        raise ProviderRateLimitError()  # pragma: no cover - loop always returns/raises

    @staticmethod
    def _parse_usage(usage: Mapping[str, Any] | None) -> tuple[int, int, int]:
        """Map OpenAI usage fields to (input, output, cached) token counts."""
        if not isinstance(usage, Mapping):
            return 0, 0, 0
        input_tokens = _as_int(_first_present(usage, ("prompt_tokens", "input_tokens"))) or 0
        output_tokens = _as_int(_first_present(usage, ("completion_tokens", "output_tokens"))) or 0
        details = usage.get("prompt_tokens_details")
        cached = None
        if isinstance(details, Mapping):
            cached = _as_int(details.get("cached_tokens"))
        if cached is None:
            cached = _as_int(usage.get("cached_tokens"))
        return input_tokens, output_tokens, cached or 0

    @staticmethod
    def _parse_cost(usage: Mapping[str, Any] | None) -> float | None:
        """Return the provider-reported USD cost, or ``None`` when absent.

        OpenCode reports ``usage.cost`` (and ``usage.opencode.list_cost``).
        A missing value is *unknown*, never zero.
        """
        if not isinstance(usage, Mapping):
            return None
        cost = _as_float(_first_present(usage, ("cost", "total_cost")))
        if cost is None:
            details = usage.get("opencode")
            if isinstance(details, Mapping):
                cost = _as_float(details.get("list_cost"))
        return cost

    def _build_payload(self, request: ChatRequest) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "stream": bool(request.stream),
        }
        cap = self.max_tokens_cap
        max_tokens = (
            min(request.max_tokens, cap)
            if request.max_tokens is not None and cap is not None
            else (request.max_tokens if request.max_tokens is not None else cap)
        )
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.tools is not None:
            payload["tools"] = request.tools
        if request.stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    async def _chat_stream(self, payload: Mapping[str, Any], started: float) -> ChatResponse:
        """Consume an SSE stream and accumulate text, tool calls and usage."""
        url = self._url("/chat/completions")
        for attempt in range(1, self.max_retries + 1):
            content_parts: list[str] = []
            tool_calls: dict[int, dict[str, Any]] = {}
            usage: dict[str, Any] = {}
            try:
                async with self._client() as client:
                    async with client.stream(
                        "POST", url, json=dict(payload), headers=self._headers(), timeout=self.timeout
                    ) as response:
                        if response.status_code == 429 and attempt < self.max_retries:
                            await response.aread()
                            await self._backoff(attempt, response.headers.get("retry-after"))
                            continue
                        if response.status_code >= 400:
                            await response.aread()
                            self._raise_for_status(response)
                        async for line in response.aiter_lines():
                            line = line.strip()
                            if not line.startswith("data:"):
                                continue
                            chunk_text = line[5:].strip()
                            if chunk_text == "[DONE]":
                                break
                            try:
                                chunk = json.loads(chunk_text)
                            except (json.JSONDecodeError, TypeError):
                                continue
                            if not isinstance(chunk, dict):
                                continue
                            if isinstance(chunk.get("usage"), Mapping):
                                usage = dict(chunk["usage"])
                            choices = chunk.get("choices") or []
                            if not choices:
                                continue
                            delta = (choices[0] or {}).get("delta") or {}
                            if isinstance(delta.get("content"), str):
                                content_parts.append(delta["content"])
                            for call in delta.get("tool_calls") or []:
                                index = int(call.get("index", 0))
                                entry = tool_calls.setdefault(
                                    index,
                                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                                )
                                if call.get("id"):
                                    entry["id"] = call["id"]
                                function = call.get("function") or {}
                                if function.get("name"):
                                    entry["function"]["name"] += function["name"]
                                if function.get("arguments"):
                                    entry["function"]["arguments"] += function["arguments"]
            except httpx.TimeoutException as exc:
                raise ProviderTimeoutError("Provider stream timed out") from exc
            except httpx.RequestError as exc:
                raise ProviderConnectionError("Provider stream connection failed") from exc
            input_tokens, output_tokens, cached_tokens = self._parse_usage(usage)
            calls = [tool_calls[key] for key in sorted(tool_calls)] or None
            cost_usd = self._parse_cost(usage)
            note_paid_success(self.base_url, cost_usd)
            return ChatResponse(
                content="".join(content_parts),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_tokens=cached_tokens,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                cost_usd=cost_usd,
                raw={"stream": True, "usage": usage},
                tool_calls=calls,
            )
        raise ProviderRateLimitError()  # pragma: no cover

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """POST ``/chat/completions`` and normalize content, tools and usage."""
        started = time.perf_counter()
        payload = self._build_payload(request)
        if request.stream:
            return await self._chat_stream(payload, started)
        data = await self._request_json("POST", "/chat/completions", payload)
        choices = data.get("choices") or []
        message: Mapping[str, Any] = {}
        if choices and isinstance(choices[0], Mapping):
            candidate = choices[0].get("message")
            if isinstance(candidate, Mapping):
                message = candidate
        input_tokens, output_tokens, cached_tokens = self._parse_usage(data.get("usage"))
        cost_usd = self._parse_cost(data.get("usage"))
        note_paid_success(self.base_url, cost_usd)
        return ChatResponse(
            content=message.get("content") or "",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            cost_usd=cost_usd,
            raw=data,
            tool_calls=message.get("tool_calls") or None,
        )

    async def list_models(self) -> list[ProviderModel]:
        """GET ``/models``; publish only facts the provider actually returned."""
        data = await self._request_json("GET", self.models_path, timeout=min(self.timeout, 10.0))
        items = data.get("data")
        if not isinstance(items, list):
            raise ProviderError("Provider /models response has no 'data' list")
        models: list[ProviderModel] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            model = self._to_provider_model(item)
            if model is not None:
                models.append(model)
        return models

    def _to_provider_model(self, item: Mapping[str, Any]) -> ProviderModel | None:
        model_id = _first_present(item, ("id", "model_id", "name"))
        if not isinstance(model_id, str) or not model_id:
            return None
        raw_caps = item.get("capabilities")
        capabilities = (
            tuple(str(cap) for cap in raw_caps) if isinstance(raw_caps, (list, tuple)) else ()
        )
        supports_tools = _first_present(item, ("supports_tools", "tool_support", "supports_tool_calls"))
        if supports_tools is None and capabilities:
            supports_tools = bool({"tools", "tool_use", "tool_calls"} & set(capabilities))
        supports_streaming = _first_present(item, ("supports_streaming", "streaming_supported"))
        if supports_streaming is None and capabilities:
            supports_streaming = "streaming" in capabilities
        pricing = item.get("pricing")
        version = _first_present(item, ("version", "model_version"))
        return ProviderModel(
            id=model_id,
            api_id=model_id,
            # CLI aliases are OpenCode-specific; never inferred here.
            cli_alias=None,
            name=item.get("name") if isinstance(item.get("name"), str) else None,
            context_window=_as_int(_first_present(item, ("context_window", "context_length", "max_context"))),
            max_output_tokens=_as_int(_first_present(item, ("max_output_tokens", "max_tokens"))),
            supports_tools=bool(supports_tools) if supports_tools is not None else None,
            supports_streaming=bool(supports_streaming) if supports_streaming is not None else None,
            capabilities=capabilities,
            pricing=dict(pricing) if isinstance(pricing, Mapping) else None,
            version=str(version) if version is not None else None,
            raw=dict(item),
        )

    async def health_check(self) -> bool:
        """Return ``True`` if ``/models`` responds successfully."""
        try:
            data = await self._request_json("GET", self.models_path, timeout=min(self.timeout, 10.0))
        except (ProviderError, ValueError):
            return False
        return isinstance(data.get("data"), list)

    def __repr__(self) -> str:
        # Deliberately omit the API key; redact() documents the policy.
        return (
            f"<{type(self).__name__} base_url={self.base_url!r} "
            f"api_key={redact(self._api_key)} is_mock={self.is_mock}>"
        )
