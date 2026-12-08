"""Google Gemini ``generateContent`` adapter.

The platform's :class:`ChatRequest` is translated to the Gemini API wire
format (https://ai.google.dev/api/generate-content):

* OpenAI ``system`` messages become ``systemInstruction`` parts.
* OpenAI tool definitions become ``tools[].functionDeclarations`` (with a
  JSON-schema -> Gemini ``Schema`` type-name mapping).
* Gemini ``functionCall`` parts become OpenAI-shaped ``tool_calls``; OpenAI
  ``role="tool"`` messages become ``functionResponse`` parts in a ``user``
  turn.
* ``usageMetadata.promptTokenCount`` / ``candidatesTokenCount`` /
  ``cachedContentTokenCount`` map to input / output / cached tokens.
* Prompt blocks (``promptFeedback.blockReason``), blocked safety ratings, and
  safety-related candidate ``finishReason`` values raise
  :class:`ProviderContentFilteredError` — safety signals are never treated as
  a normal response.

Streaming uses ``:streamGenerateContent?alt=sse`` and accumulates text,
function calls, and the latest usage metadata into one :class:`ChatResponse`.

Credentials come from the constructor or ``GEMINI_API_KEY`` (fallback
``GOOGLE_API_KEY``) and are sent only in the ``x-goog-api-key`` header.  No
model identifiers, capabilities, safety thresholds, or prices are hard-coded;
``request.model`` is passed through and ``list_models`` publishes only fields
the provider actually returned.  This adapter does not weaken Gemini's default
safety settings.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Mapping
from urllib.parse import quote

import httpx

from .base import (
    ChatRequest,
    ChatResponse,
    ProviderAdapter,
    ProviderConnectionError,
    ProviderContentFilteredError,
    ProviderError,
    ProviderHTTPError,
    ProviderModel,
    ProviderRateLimitError,
    ProviderTimeoutError,
    redact,
)
from .openai_compatible import validate_base_url

__all__ = [
    "GeminiAdapter",
    "translate_messages",
    "translate_tools",
    "parse_response",
    "DEFAULT_GEMINI_BASE_URL",
    "GEMINI_API_KEY_ENV",
]

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_API_KEY_ENV = "GEMINI_API_KEY"
GOOGLE_API_KEY_ENV = "GOOGLE_API_KEY"
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_BASE = 0.5

_SAFETY_FINISH_REASONS = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "ESCALATION",
        "PUP_LIMITED_DISABLED",
    }
)
_TYPE_NAMES = {
    "object": "OBJECT",
    "string": "STRING",
    "number": "NUMBER",
    "integer": "INTEGER",
    "boolean": "BOOLEAN",
    "array": "ARRAY",
    "null": "NULL",
}


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, Mapping) and part.get("type") == "text":
                parts.append(str(part.get("text") or ""))
        return "".join(parts)
    return ""


def _map_schema(schema: Any) -> Any:
    """Map JSON-schema type names to Gemini's uppercase Schema type names."""
    if isinstance(schema, list):
        return [_map_schema(item) for item in schema]
    if not isinstance(schema, Mapping):
        return schema
    mapped: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "type" and isinstance(value, str):
            mapped[key] = _TYPE_NAMES.get(value.lower(), value)
        elif key in {"properties", "patternProperties", "$defs", "definitions"} and isinstance(value, Mapping):
            mapped[key] = {name: _map_schema(entry) for name, entry in value.items()}
        elif key == "items":
            mapped[key] = _map_schema(value)
        else:
            mapped[key] = value
    return mapped


def translate_messages(messages: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    """Return ``(system_instruction, contents)`` in Gemini wire shape."""
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    id_to_name: dict[str, str] = {}
    pending_responses: list[dict[str, Any]] = []

    def flush_responses() -> None:
        if pending_responses:
            contents.append({"role": "user", "parts": list(pending_responses)})
            pending_responses.clear()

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
            call_id = str(message.get("tool_call_id") or "")
            response: dict[str, Any] = {
                "functionResponse": {
                    "name": str(message.get("name") or id_to_name.get(call_id) or "function"),
                    "response": {"output": message.get("content")},
                }
            }
            if call_id:
                response["functionResponse"]["id"] = call_id
            pending_responses.append(response)
            continue

        flush_responses()
        if role == "user":
            contents.append({"role": "user", "parts": [{"text": _text_from_content(message.get("content"))}]})
            continue
        if role == "assistant":
            parts: list[dict[str, Any]] = []
            text = _text_from_content(message.get("content"))
            if text:
                parts.append({"text": text})
            for index, call in enumerate(message.get("tool_calls") or []):
                if not isinstance(call, Mapping):
                    continue
                function = call.get("function") if isinstance(call.get("function"), Mapping) else {}
                name = str(function.get("name") or "")
                arguments = function.get("arguments")
                try:
                    args = json.loads(arguments) if isinstance(arguments, str) else (arguments or {})
                except (TypeError, ValueError):
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                call_id = str(call.get("id") or f"call_gemini_{index}")
                id_to_name[call_id] = name
                parts.append({"functionCall": {"name": name, "args": args, "id": call_id}})
            if parts:
                contents.append({"role": "model", "parts": parts})

    flush_responses()
    return ("\n\n".join(system_parts) or None), contents


def translate_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Map OpenAI function tools to Gemini ``functionDeclarations``."""
    declarations: list[dict[str, Any]] = []
    for tool in tools or []:
        if not isinstance(tool, Mapping):
            continue
        function = tool.get("function") if isinstance(tool.get("function"), Mapping) else None
        if function is None and tool.get("type") in (None, "function"):
            function = tool
        if function is None:
            continue
        name = function.get("name")
        if not isinstance(name, str) or not name:
            continue
        declaration: dict[str, Any] = {"name": name}
        description = function.get("description")
        if isinstance(description, str) and description:
            declaration["description"] = description
        parameters = function.get("parameters") or function.get("input_schema")
        if isinstance(parameters, Mapping):
            declaration["parameters"] = _map_schema(parameters)
        declarations.append(declaration)
    return [{"functionDeclarations": declarations}] if declarations else []


def _check_safety(data: Mapping[str, Any]) -> None:
    """Raise when Gemini reports a prompt or candidate safety block."""
    feedback = data.get("promptFeedback")
    if isinstance(feedback, Mapping):
        reason = feedback.get("blockReason")
        if isinstance(reason, str) and reason and reason != "BLOCK_REASON_UNSPECIFIED":
            raise ProviderContentFilteredError(f"Gemini prompt blocked: {reason[:64]}")
    for candidate in data.get("candidates") or []:
        if not isinstance(candidate, Mapping):
            continue
        finish = candidate.get("finishReason")
        if isinstance(finish, str) and finish in _SAFETY_FINISH_REASONS:
            raise ProviderContentFilteredError(f"Gemini candidate finish reason: {finish}")
        for rating in candidate.get("safetyRatings") or []:
            if isinstance(rating, Mapping) and rating.get("blocked") is True:
                category = str(rating.get("category") or "unknown")[:64]
                raise ProviderContentFilteredError(f"Gemini safety rating blocked: {category}")


def parse_response(data: Mapping[str, Any]) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Return ``(content, tool_calls, usage)`` from one Gemini response object.

    Raises :class:`ProviderContentFilteredError` on any safety block reported
    in the response, before text is returned to the caller.
    """
    _check_safety(data)
    content_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for candidate in data.get("candidates") or []:
        if not isinstance(candidate, Mapping):
            continue
        content = candidate.get("content")
        if not isinstance(content, Mapping):
            continue
        for index, part in enumerate(content.get("parts") or []):
            if not isinstance(part, Mapping) or part.get("thought") is True:
                continue
            if isinstance(part.get("text"), str):
                content_parts.append(part["text"])
            elif isinstance(part.get("functionCall"), Mapping):
                call = part["functionCall"]
                args = call.get("args") or {}
                try:
                    serialized = json.dumps(args, sort_keys=True)
                except (TypeError, ValueError):
                    serialized = "{}"
                tool_calls.append(
                    {
                        "id": str(call.get("id") or f"call_gemini_{index}"),
                        "type": "function",
                        "function": {"name": str(call.get("name") or ""), "arguments": serialized},
                    }
                )
    usage = dict(data.get("usageMetadata") or {}) if isinstance(data.get("usageMetadata"), Mapping) else {}
    return "".join(content_parts), tool_calls, usage


def _usage_tuple(usage: Mapping[str, Any]) -> tuple[int, int, int]:
    prompt = _as_int(usage.get("promptTokenCount")) or 0
    tool_prompt = _as_int(usage.get("toolUsePromptTokenCount")) or 0
    output = _as_int(usage.get("candidatesTokenCount")) or 0
    cached = _as_int(usage.get("cachedContentTokenCount")) or 0
    return prompt + tool_prompt, output, cached


def _error_label(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, Mapping):
        return None
    error = body.get("error")
    if isinstance(error, Mapping):
        label = error.get("status") or error.get("reason")
        if isinstance(label, str) and label.isascii() and label.isprintable():
            return label[:64]
    return None


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if status < 400:
        return
    label = _error_label(response)
    detail = f" status={label}" if label else ""
    if status == 429:
        raise ProviderRateLimitError()
    if status in (408, 504):
        raise ProviderTimeoutError(f"Gemini returned HTTP {status}{detail}")
    if label and ("SAFETY" in label.upper() or "BLOCKED" in label.upper()):
        raise ProviderContentFilteredError(f"Gemini request blocked ({label})")
    raise ProviderHTTPError(status, f"Gemini returned HTTP {status}{detail}")


class GeminiAdapter(ProviderAdapter):
    """Adapter for the Gemini ``generateContent`` API.

    Args:
        base_url: Version base URL (default ``https://generativelanguage.googleapis.com/v1beta``).
        api_key: Key supplied by the caller; otherwise ``GEMINI_API_KEY`` or
            ``GOOGLE_API_KEY`` from the environment.
        timeout: Per-request timeout in seconds.
        max_retries: Attempts for HTTP 429 (bounded exponential backoff).
        allowed_hosts: Optional SSRF hostname allowlist.
        max_tokens_cap: Optional upper bound applied to ``maxOutputTokens``.
        client: Injected ``httpx.AsyncClient`` (mock transport in tests).
        sleep_fn: Injected async sleep callable (tests).
    """

    provider_type = "gemini"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        api_key_env: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        allowed_hosts: list[str] | None = None,
        allow_private_hosts: bool = True,
        max_tokens_cap: int | None = None,
        models_path: str = "/models",
        client: httpx.AsyncClient | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        resolved_base = base_url or os.getenv("GEMINI_BASE_URL") or DEFAULT_GEMINI_BASE_URL
        self.base_url = validate_base_url(
            resolved_base,
            allowed_hosts=allowed_hosts,
            allow_private_hosts=allow_private_hosts,
        )
        if api_key is not None:
            resolved_key = api_key
        elif api_key_env:
            resolved_key = os.getenv(api_key_env)
        else:
            resolved_key = os.getenv(GEMINI_API_KEY_ENV) or os.getenv(GOOGLE_API_KEY_ENV)
        self._api_key = resolved_key
        self.timeout = float(timeout)
        self.max_retries = max(1, int(max_retries))
        self.backoff_base = float(backoff_base)
        self.max_tokens_cap = max_tokens_cap
        self.models_path = models_path
        self._injected_client = client
        self._sleep = sleep_fn or asyncio.sleep

    def _url(self, path: str) -> str:
        if path.lower().startswith(("http://", "https://")):
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def _content_url(self, model: str, *, stream: bool = False) -> str:
        name = model if model.startswith("models/") else f"models/{model}"
        suffix = ":streamGenerateContent?alt=sse" if stream else ":generateContent"
        return self._url(f"{quote(name, safe='/')}{suffix}")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key:
            headers["x-goog-api-key"] = self._api_key
        return headers

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._injected_client is not None:
            yield self._injected_client
            return
        async with httpx.AsyncClient(follow_redirects=False) as client:
            yield client

    async def _backoff(self, attempt: int) -> None:
        await self._sleep(min(self.backoff_base * (2 ** max(0, attempt - 1)), 60.0))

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
                raise ProviderTimeoutError("Gemini request timed out") from exc
            except httpx.RequestError as exc:
                raise ProviderConnectionError("Gemini connection failed") from exc
            if response.status_code == 429 and attempt < self.max_retries:
                await self._backoff(attempt)
                continue
            _raise_for_status(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise ProviderError("Gemini returned invalid JSON") from exc
            if not isinstance(data, dict):
                raise ProviderError("Gemini returned a non-object JSON body")
            return data
        raise ProviderRateLimitError()  # pragma: no cover - loop always returns/raises

    def _build_payload(self, request: ChatRequest) -> dict[str, Any]:
        system, contents = translate_messages(request.messages)
        payload: dict[str, Any] = {"contents": contents}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        tools = translate_tools(request.tools)
        if tools:
            payload["tools"] = tools
        generation: dict[str, Any] = {}
        if request.max_tokens is not None:
            max_tokens = request.max_tokens
            if self.max_tokens_cap is not None:
                max_tokens = min(max_tokens, self.max_tokens_cap)
            generation["maxOutputTokens"] = max_tokens
        if request.temperature is not None:
            generation["temperature"] = request.temperature
        if generation:
            payload["generationConfig"] = generation
        return payload

    @staticmethod
    def _merge_usage(target: dict[str, Any], incoming: Mapping[str, Any]) -> None:
        for key, value in incoming.items():
            number = _as_int(value)
            if number is None:
                continue
            if key == "candidatesTokenCount" and number == 0 and target.get(key):
                continue  # keep a nonzero value seen on an earlier chunk
            target[key] = number

    async def _chat_stream(self, url: str, payload: Mapping[str, Any], started: float) -> ChatResponse:
        content_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        usage: dict[str, Any] = {}
        try:
            async with self._client() as client:
                async with client.stream(
                    "POST", url, json=dict(payload),
                    headers=self._headers(), timeout=self.timeout,
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        _raise_for_status(response)
                    async for line in response.aiter_lines():
                        line = line.strip()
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
                        text, calls, chunk_usage = parse_response(data)
                        if text:
                            content_parts.append(text)
                        tool_calls.extend(calls)
                        self._merge_usage(usage, chunk_usage)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Gemini stream timed out") from exc
        except httpx.RequestError as exc:
            raise ProviderConnectionError("Gemini stream connection failed") from exc

        input_tokens, output_tokens, cached_tokens = _usage_tuple(usage)
        return ChatResponse(
            content="".join(content_parts),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            latency_ms=(time.perf_counter() - started) * 1000.0,
            cost_usd=None,
            raw={"stream": True, "usageMetadata": usage},
            tool_calls=tool_calls or None,
        )

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Execute a generateContent call and normalize content/tools/usage."""
        if not self._api_key:
            raise ProviderError(
                f"Gemini API key is missing: pass api_key or set {GEMINI_API_KEY_ENV} "
                f"(or {GOOGLE_API_KEY_ENV})"
            )
        started = time.perf_counter()
        payload = self._build_payload(request)
        if request.stream:
            return await self._chat_stream(self._content_url(request.model, stream=True), payload, started)
        data = await self._request_json("POST", self._content_url(request.model), payload)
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
        """GET ``/models``; publish only fields the provider actually returned."""
        data = await self._request_json("GET", self.models_path, timeout=min(self.timeout, 10.0))
        items = data.get("models")
        if not isinstance(items, list):
            raise ProviderError("Gemini /models response has no 'models' list")
        models: list[ProviderModel] = []
        for item in items:
            if not isinstance(item, Mapping):
                continue
            model_id = item.get("name")
            if not isinstance(model_id, str) or not model_id:
                continue
            methods = item.get("supportedGenerationMethods")
            capabilities = tuple(str(m) for m in methods) if isinstance(methods, (list, tuple)) else ()
            supports_streaming = "streamGenerateContent" in capabilities if capabilities else None
            models.append(
                ProviderModel(
                    id=model_id,
                    api_id=model_id,
                    name=str(item["displayName"]) if isinstance(item.get("displayName"), str) else None,
                    context_window=_as_int(item.get("inputTokenLimit")),
                    max_output_tokens=_as_int(item.get("outputTokenLimit")),
                    supports_streaming=supports_streaming,
                    capabilities=capabilities,
                    raw=dict(item),
                )
            )
        return models

    async def health_check(self) -> bool:
        try:
            data = await self._request_json("GET", self.models_path, timeout=min(self.timeout, 10.0))
        except (ProviderError, ValueError):
            return False
        return isinstance(data.get("models"), list)

    def __repr__(self) -> str:
        return (
            f"<{type(self).__name__} base_url={self.base_url!r} "
            f"api_key={redact(self._api_key)} is_mock={self.is_mock}>"
        )
