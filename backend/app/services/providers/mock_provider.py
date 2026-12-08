"""Deterministic mock provider for tests and local demos.

This provider NEVER represents itself as a real model: ``is_mock`` is True on
the class, on responses, on advertised models, and in the raw payload.  All
outputs are deterministic functions of the request; no network calls occur.
"""

from __future__ import annotations

import json
from typing import Any

from .base import ChatRequest, ChatResponse, ProviderAdapter, ProviderModel

__all__ = ["MockProvider", "MOCK_MODEL_ECHO", "MOCK_MODEL_TOOLS"]

MOCK_MODEL_ECHO = "mock-echo"
MOCK_MODEL_TOOLS = "mock-tools"


def _word_count(text: str) -> int:
    return len(text.split())


def _fixture_argument(schema: dict[str, Any], echo_text: str) -> Any:
    """Produce a deterministic fixture value for one JSON-schema property."""
    kind = schema.get("type")
    if kind == "integer":
        return _word_count(echo_text)
    if kind == "number":
        return float(_word_count(echo_text))
    if kind == "boolean":
        return True
    if kind == "array":
        return [echo_text]
    if kind == "object":
        return {}
    return echo_text


class MockProvider(ProviderAdapter):
    """Echo-style deterministic adapter with a tool-call fixture.

    Args:
        echo_prefix: Prefix prepended to the echoed user message.
        latency_ms: Fixed reported latency (default 0.0 for reproducibility).
        models: Optional custom mock model catalog.  Unknown fields stay None.
    """

    provider_type = "mock"
    is_mock = True

    def __init__(
        self,
        *,
        echo_prefix: str = "mock echo:",
        latency_ms: float = 0.0,
        models: list[ProviderModel] | None = None,
    ) -> None:
        self.echo_prefix = echo_prefix
        self._latency_ms = float(latency_ms)
        self._models = models if models is not None else self._default_models()

    @staticmethod
    def _default_models() -> list[ProviderModel]:
        """Return the fixed, explicitly mock model catalog."""
        return [
            ProviderModel(
                id=MOCK_MODEL_ECHO,
                name="Mock echo model (not a real model)",
                context_window=4096,
                supports_tools=False,
                supports_streaming=True,
                capabilities=("chat",),
                is_mock=True,
                raw={"mock": True},
            ),
            ProviderModel(
                id=MOCK_MODEL_TOOLS,
                name="Mock tool-call model (not a real model)",
                context_window=4096,
                supports_tools=True,
                supports_streaming=True,
                capabilities=("chat", "tools"),
                is_mock=True,
                raw={"mock": True},
            ),
        ]

    async def list_models(self) -> list[ProviderModel]:
        """Return the fixed mock catalog; every entry is flagged as mock."""
        return list(self._models)

    @staticmethod
    def _last_user_text(messages: list[dict[str, Any]]) -> str:
        for message in reversed(messages):
            if isinstance(message, dict) and message.get("role") == "user":
                content = message.get("content")
                if isinstance(content, str):
                    return content
                if isinstance(content, list):  # multimodal content parts
                    return " ".join(
                        str(part.get("text", ""))
                        for part in content
                        if isinstance(part, dict) and part.get("type") == "text"
                    )
        return ""

    def _tool_call(self, request: ChatRequest, echo_text: str) -> dict[str, Any] | None:
        """Return a deterministic tool call for the first supplied tool."""
        if not request.tools:
            return None
        tool = request.tools[0] or {}
        function = tool.get("function") if isinstance(tool, dict) else None
        if not isinstance(function, dict):
            return None
        name = str(function.get("name") or "mock_tool")
        parameters = function.get("parameters")
        properties: dict[str, Any] = {}
        if isinstance(parameters, dict) and isinstance(parameters.get("properties"), dict):
            properties = parameters["properties"]
        arguments = {key: _fixture_argument(schema or {}, echo_text) for key, schema in properties.items()}
        return {
            "id": "call_mock_1",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments, sort_keys=True)},
        }

    async def chat(self, request: ChatRequest) -> ChatResponse:
        """Return a deterministic echo and, when tools are given, a tool call."""
        user_text = self._last_user_text(request.messages)
        content = f"{self.echo_prefix} {user_text}".strip()
        input_tokens = sum(
            _word_count(str(message.get("content", "")))
            for message in request.messages
            if isinstance(message, dict)
        )
        output_tokens = _word_count(content)
        tool_call = self._tool_call(request, user_text)
        message: dict[str, Any] = {"role": "assistant", "content": content}
        if tool_call is not None:
            message["tool_calls"] = [tool_call]
        raw = {
            "mock": True,
            "provider_type": "mock",
            "model": request.model,
            "stream": bool(request.stream),
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": input_tokens,
                "completion_tokens": output_tokens,
                "cached_tokens": 0,
            },
        }
        return ChatResponse(
            content=content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=0,
            latency_ms=self._latency_ms,
            raw=raw,
            tool_calls=[tool_call] if tool_call is not None else None,
            is_mock=True,
        )

    async def health_check(self) -> bool:
        """Always healthy: the mock provider performs no I/O."""
        return True
