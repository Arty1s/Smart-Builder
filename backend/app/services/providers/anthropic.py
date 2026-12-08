"""Anthropic Messages API adapter (``POST /v1/messages``).

The adapter translates the platform's provider-agnostic :class:`ChatRequest`
into Anthropic wire format:

* OpenAI-style ``system`` messages become the top-level ``system`` parameter.
* OpenAI tool definitions (``function.name`` / ``function.parameters``) become
  Anthropic ``tools`` entries (``name`` / ``input_schema``).
* Assistant ``tool_calls`` become ``tool_use`` content blocks; OpenAI
  ``role="tool"`` messages become ``tool_result`` blocks in a ``user`` turn.
* Response ``usage.input_tokens`` / ``usage.output_tokens`` (and
  ``cache_read_input_tokens``) map to the normalized usage fields.  Prices are
  never inferred: ``cost_usd`` stays ``None`` unless a provider reports one.
* Streaming uses Anthropic SSE events (``message_start``, ``content_block_*``,
  ``message_delta``, ``message_stop``) and accumulates text, tool input and
  usage into one :class:`ChatResponse`.

Credentials come from the constructor or ``ANTHROPIC_API_KEY`` (or a custom
``api_key_env``); they are only ever sent in the ``x-api-key`` header and are
never logged, serialized, or included in an exception.

No model identifiers, capabilities, or prices are hard-coded: ``request.model``
is passed through and ``list_models`` publishes only fields actually returned
by the provider.  See https://platform.claude.com/docs/en/api/messages and
https://platform.claude.com/docs/en/build-with-claude/streaming.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, AsyncIterator, Awaitable, Callable, Mapping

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
from .openai_compatible import validate_base_url

__all__ = [
    "AnthropicAdapter",
    "translate_messages",
    "translate_tools",
    "parse_response",
    "DEFAULT_ANTHROPIC_BASE_URL",
    "ANTHROPIC_API_KEY_ENV",
    "ANTHROPIC_BASE_URL_ENV",
]

DEFAULT_ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_API_KEY_ENV = "ANTHROPIC_API_KEY"
ANTHROPIC_BASE_URL_ENV = "ANTHROPIC_BASE_URL"
DEFAULT_ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_BASE = 0.5


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _text_from_content(content: Any) -> str:
    """Extract plain text from a string or a list of text-shaped parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, Mapping):
                if part.get("type") == "text" and isinstance(part.get("text"), str):
                    parts.append(part["text"])
                elif part.get("type") == "input_json_delta" and isinstance(part.get("partial_json"), str):
                    parts.append(part["partial_json"])
        return "".join(parts)
    return ""


def _user_part(part: Any) -> Any:
    """Map one OpenAI-ish content part to an Anthropic content block."""
    if isinstance(part, str):
        return {"type": "text", "text": part}
    if not isinstance(part, Mapping):
        return {"type": "text", "text": str(part)}
    kind = part.get("type")
    if kind == "text":
        return {"type": "text", "text": str(part.get("text") or "")}
    if kind == "image_url":
        url = part.get("image_url")
        image_url = url.get("url") if isinstance(url, Mapping) else url
        if isinstance(image_url, str) and image_url:
            return {"type": "image", "source": {"type": "url", "url": image_url}}
    # Already Anthropic-shaped (or unknown): preserve rather than invent.
    return dict(part)


def translate_messages(messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    """Return ``(system, messages)`` in Anthropic Messages API shape.

    Pure function (no I/O) so the translation can be unit-tested without a key.
    Consecutive OpenAI ``tool`` messages are folded into one ``user`` turn as
    required by the Messages API.
    """
    system_parts: list[str] = []
    translated: list[dict[str, Any]] = []
    pending_results: list[dict[str, Any]] = []

    def flush_results() -> None:
        if pending_results:
            translated.append({"role": "user", "content": list(pending_results)})
            pending_results.clear()

    for message in messages or []:
        if not isinstance(message, Mapping):
            continue
        role = message.get("role")
        if role == "system":
            text = _text_from_content(message.get("content"))
            if text:
                system_parts.append(text)
            continue
        if role == "tool":
            result: dict[str, Any] = {
                "type": "tool_result",
                "tool_use_id": str(message.get("tool_call_id") or ""),
                "content": (
                    [_user_part(part) for part in message["content"]]
                    if isinstance(message.get("content"), list)
                    else str(message.get("content") or "")
                ),
            }
            if message.get("is_error") is True:
                result["is_error"] = True
            pending_results.append(result)
            continue

        flush_results()
        if role == "user":
            content = message.get("content")
            if isinstance(content, list):
                translated.append({"role": "user", "content": [_user_part(part) for part in content]})
            else:
                translated.append({"role": "user", "content": str(content or "")})
            continue
        if role == "assistant":
            content = message.get("content")
            blocks: list[dict[str, Any]] = []
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, Mapping) and part.get("type") == "text":
                        text = str(part.get("text") or "")
                        if text:
                            blocks.append({"type": "text", "text": text})
                    elif isinstance(part, Mapping):
                        blocks.append(dict(part))
                    elif part:
                        blocks.append({"type": "text", "text": str(part)})
            else:
                text = str(content or "")
                if text:
                    blocks.append({"type": "text", "text": text})
            for call in message.get("tool_calls") or []:
                if not isinstance(call, Mapping):
                    continue
                function = call.get("function") if isinstance(call.get("function"), Mapping) else {}
                arguments = function.get("arguments")
                try:
                    tool_input = json.loads(arguments) if isinstance(arguments, str) else (arguments or {})
                except (TypeError, ValueError):
                    tool_input = {}
                if not isinstance(tool_input, dict):
                    tool_input = {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(call.get("id") or ""),
                        "name": str(function.get("name") or ""),
                        "input": tool_input,
                    }
                )
            translated.append({"role": "assistant", "content": blocks or ""})

    flush_results()
    return ("\n\n".join(system_parts) or None), translated


def translate_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Map OpenAI function tool definitions to Anthropic tool definitions."""
    translated: list[dict[str, Any]] = []
    for tool in tools or []:
        if not isinstance(tool, Mapping):
            continue
        if "input_schema" in tool and "name" in tool:
            translated.append(dict(tool))  # already Anthropic-shaped
            continue
        function = tool.get("function") if isinstance(tool.get("function"), Mapping) else None
        if function is None and tool.get("type") in (None, "function"):
            function = tool  # bare {name, description, parameters}
        if function is None:
            continue
        name = function.get("name")
        if not isinstance(name, str) or not name:
            continue
        schema = function.get("parameters") or function.get("input_schema")
        if not isinstance(schema, dict) or not schema:
            schema = {"type": "object", "properties": {}}
        entry: dict[str, Any] = {"name": name, "input_schema": schema}
        description = function.get("description")
        if isinstance(description, str) and description:
            entry["description"] = description
        translated.append(entry)
    return translated


def parse_response(data: Mapping[str, Any]) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Return ``(content, tool_calls, usage)`` from a Messages API object."""
    content_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for block in data.get("content") or []:
        if not isinstance(block, Mapping):
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            content_parts.append(block["text"])
        elif block.get("type") == "tool_use":
            arguments = block.get("input")
            try:
                serialized = json.dumps(arguments if arguments is not None else {}, sort_keys=True)
            except (TypeError, ValueError):
                serialized = "{}"
            tool_calls.append(
                {
                    "id": str(block.get("id") or ""),
                    "type": "function",
                    "function": {"name": str(block.get("name") or ""), "arguments": serialized},
                }
            )
    usage = dict(data.get("usage") or {}) if isinstance(data.get("usage"), Mapping) else {}
    return "".join(content_parts), tool_calls, usage


def _usage_tuple(usage: Mapping[str, Any]) -> tuple[int, int, int]:
    input_tokens = _as_int(usage.get("input_tokens")) or 0
    output_tokens = _as_int(usage.get("output_tokens")) or 0
    cached = _as_int(usage.get("cache_read_input_tokens")) or 0
    return input_tokens, output_tokens, cached


def _parse_retry_after(response: httpx.Response) -> float | None:
    header = response.headers.get("retry-after")
    if not header:
        return None
    try:
        return float(header)
    except ValueError:
        try:
            when = parsedate_to_datetime(header)
            return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            return None


def _error_label(response: httpx.Response) -> str | None:
    """Return a sanitized error *type* only; never echo body text or headers."""
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, Mapping):
        return None
    error = body.get("error")
    if not isinstance(error, Mapping):
        return None
    label = error.get("type")
    if isinstance(label, str) and label.isascii() and label.isprintable():
        return label[:64]
    return None


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if status < 400:
        return
    label = _error_label(response)
    detail = f" type={label}" if label else ""
    if status == 429:
        raise ProviderRateLimitError(retry_after=_parse_retry_after(response))
    if status in (408, 504):
        raise ProviderTimeoutError(f"Anthropic returned HTTP {status}{detail}")
    raise ProviderHTTPError(status, f"Anthropic returned HTTP {status}{detail}")


class AnthropicAdapter(ProviderAdapter):
    """Adapter for the Anthropic Messages API.

    Args:
        base_url: Version base URL (default ``https://api.anthropic.com/v1``);
            may also come from ``ANTHROPIC_BASE_URL``.  Validated as absolute
            http(s) with no embedded credentials.
        api_key: Key supplied by the caller; otherwise read from
            ``api_key_env`` (``ANTHROPIC_API_KEY`` by default).
        timeout: Per-request timeout in seconds.
        max_retries: Attempts for HTTP 429 (bounded exponential backoff).
        allowed_hosts: Optional SSRF hostname allowlist.
        models_path: Path used by ``list_models`` / ``health_check``.
        client: Injected ``httpx.AsyncClient`` (mock transport in tests).
        sleep_fn: Injected async sleep callable (tests).
    """

    provider_type = "anthropic"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        api_key_env: str = ANTHROPIC_API_KEY_ENV,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        anthropic_version: str = DEFAULT_ANTHROPIC_VERSION,
        allowed_hosts: list[str] | None = None,
        allow_private_hosts: bool = True,
        models_path: str = "/models",
        client: httpx.AsyncClient | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        resolved_base = base_url or os.getenv(ANTHROPIC_BASE_URL_ENV) or DEFAULT_ANTHROPIC_BASE_URL
        self.base_url = validate_base_url(
            resolved_base,
            allowed_hosts=allowed_hosts,
            allow_private_hosts=allow_private_hosts,
        )
        self._api_key = api_key if api_key is not None else os.getenv(api_key_env)
        self.timeout = float(timeout)
        self.max_retries = max(1, int(max_retries))
        self.backoff_base = float(backoff_base)
        self.anthropic_version = str(anthropic_version)
        self.models_path = models_path
        self._injected_client = client
        self._sleep = sleep_fn or asyncio.sleep

    def _url(self, path: str) -> str:
        if path.lower().startswith(("http://", "https://")):
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "anthropic-version": self.anthropic_version,
        }
        if self._api_key:
            headers["x-api-key"] = self._api_key
        return headers

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._injected_client is not None:
            yield self._injected_client
            return
        async with httpx.AsyncClient(follow_redirects=False) as client:
            yield client

    async def _backoff(self, attempt: int, retry_after: float | None) -> None:
        delay = self.backoff_base * (2 ** max(0, attempt - 1))
        if retry_after is not None:
            delay = max(delay, retry_after)
        await self._sleep(min(delay, 60.0))

    async def _request_json(
        self, method: str, path: str, payload: Mapping[str, Any] | None = None, *, timeout: float | None = None
    ) -> dict[str, Any]:
        url = self._url(path)
        request_timeout = self.timeout if timeout is None else float(timeout)
        for attempt in range(1, self.max_retries + 1):
            try:
                async with self._client() as client:
                    response = await client.request(
                        method, url, json=dict(payload) if payload is not None else None,
                        headers=self._headers(), timeout=request_timeout,
                    )
            except httpx.TimeoutException as exc:
                raise ProviderTimeoutError("Anthropic request timed out") from exc
            except httpx.RequestError as exc:
                raise ProviderConnectionError("Anthropic connection failed") from exc
            if response.status_code == 429 and attempt < self.max_retries:
                await self._backoff(attempt, _parse_retry_after(response))
                continue
            _raise_for_status(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise ProviderError("Anthropic returned invalid JSON") from exc
            if not isinstance(data, dict):
                raise ProviderError("Anthropic returned a non-object JSON body")
            return data
        raise ProviderRateLimitError()  # pragma: no cover - loop always returns/raises

    def _build_payload(self, request: ChatRequest) -> dict[str, Any]:
        system, messages = translate_messages(request.messages)
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "max_tokens": request.max_tokens if request.max_tokens is not None else 1,
            "stream": bool(request.stream),
        }
        if system:
            payload["system"] = system
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        tools = translate_tools(request.tools)
        if tools:
            payload["tools"] = tools
        return payload

    async def _chat_stream(self, payload: Mapping[str, Any], started: float) -> ChatResponse:
        content_parts: list[str] = []
        tool_calls: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        event_name: str | None = None
        try:
            async with self._client() as client:
                async with client.stream(
                    "POST", self._url("/messages"), json=dict(payload),
                    headers=self._headers(), timeout=self.timeout,
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        _raise_for_status(response)
                    async for line in response.aiter_lines():
                        line = line.strip()
                        if line.startswith("event:"):
                            event_name = line[6:].strip()
                            continue
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            break
                        try:
                            data = json.loads(raw)
                        except (TypeError, ValueError):
                            continue
                        if not isinstance(data, Mapping):
                            continue
                        kind = data.get("type")
                        if kind == "error" or event_name == "error":
                            error = data.get("error") if isinstance(data.get("error"), Mapping) else {}
                            label = error.get("type")
                            label = str(label)[:64] if isinstance(label, str) else "stream_error"
                            raise ProviderError(f"Anthropic stream error type={label}")
                        if kind == "message_start":
                            message = data.get("message") if isinstance(data.get("message"), Mapping) else {}
                            if isinstance(message.get("usage"), Mapping):
                                usage.update(dict(message["usage"]))
                        elif kind == "content_block_start":
                            index = int(_as_int(data.get("index")) or 0)
                            block = data.get("content_block")
                            if isinstance(block, Mapping) and block.get("type") == "tool_use":
                                initial_input = block.get("input")
                                # An empty input at block start is a placeholder:
                                # the actual JSON arrives via input_json_delta.
                                arguments = (
                                    ""
                                    if not initial_input
                                    else json.dumps(initial_input, sort_keys=True)
                                )
                                tool_calls[index] = {
                                    "id": str(block.get("id") or ""),
                                    "type": "function",
                                    "function": {
                                        "name": str(block.get("name") or ""),
                                        "arguments": arguments,
                                    },
                                }
                        elif kind == "content_block_delta":
                            delta = data.get("delta") if isinstance(data.get("delta"), Mapping) else {}
                            if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                                content_parts.append(delta["text"])
                            elif delta.get("type") == "input_json_delta":
                                index = int(_as_int(data.get("index")) or 0)
                                entry = tool_calls.setdefault(
                                    index,
                                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                                )
                                partial = delta.get("partial_json")
                                if isinstance(partial, str):
                                    entry["function"]["arguments"] += partial
                        elif kind == "message_delta":
                            if isinstance(data.get("usage"), Mapping):
                                usage.update(dict(data["usage"]))
                        elif kind == "message_stop":
                            break
                        event_name = None
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Anthropic stream timed out") from exc
        except httpx.RequestError as exc:
            raise ProviderConnectionError("Anthropic stream connection failed") from exc

        for call in tool_calls.values():
            if not call["function"]["arguments"]:
                call["function"]["arguments"] = "{}"
        calls = [tool_calls[key] for key in sorted(tool_calls)] or None
        input_tokens, output_tokens, cached_tokens = _usage_tuple(usage)
        return ChatResponse(
            content="".join(content_parts),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            cost_usd=None,  # no price is inferred from a model name
            raw={"stream": True, "usage": usage},
            tool_calls=calls,
        )

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Execute a Messages API call and normalize content, tools and usage."""
        if not self._api_key:
            raise ProviderError(
                f"Anthropic API key is missing: pass api_key or set {ANTHROPIC_API_KEY_ENV}"
            )
        started = time.perf_counter()
        payload = self._build_payload(request)
        if request.stream:
            return await self._chat_stream(payload, started)
        data = await self._request_json("POST", "/messages", payload)
        content, tool_calls, usage = parse_response(data)
        input_tokens, output_tokens, cached_tokens = _usage_tuple(usage)
        return ChatResponse(
            content=content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            cost_usd=None,
            raw=data,
            tool_calls=tool_calls or None,
        )

    async def list_models(self) -> list[ProviderModel]:
        """GET ``/models`` and publish only facts the provider returned."""
        data = await self._request_json("GET", self.models_path, timeout=min(self.timeout, 10.0))
        items = data.get("data")
        if not isinstance(items, list):
            raise ProviderError("Anthropic /models response has no 'data' list")
        models: list[ProviderModel] = []
        for item in items:
            if not isinstance(item, Mapping):
                continue
            model_id = item.get("id")
            if not isinstance(model_id, str) or not model_id:
                continue
            name = item.get("display_name") or item.get("name")
            models.append(
                ProviderModel(
                    id=model_id,
                    api_id=model_id,
                    name=str(name) if isinstance(name, str) else None,
                    raw=dict(item),
                )
            )
        return models

    async def health_check(self) -> bool:
        try:
            data = await self._request_json("GET", self.models_path, timeout=min(self.timeout, 10.0))
        except (ProviderError, ValueError):
            return False
        return isinstance(data.get("data"), list)

    def __repr__(self) -> str:
        return (
            f"<{type(self).__name__} base_url={self.base_url!r} "
            f"api_key={redact(self._api_key)} is_mock={self.is_mock}>"
        )
