"""P1 provider-independence suite: all tests use mock HTTP transports.

No real inference, no credentials from the environment (except explicitly
monkeypatched dummy values), and no network calls are made.  These tests cover
Anthropic / Gemini / OpenAI translation, error normalization, per-provider
circuit breaking, credential-gated enablement, fallback, log redaction, and
OpenRouter/local configuration profiles.
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from app.services.providers import (
    ChatRequest,
    CircuitBreaker,
    GeminiAdapter,
    OpenAIAdapter,
    ProviderConnectionError,
    ProviderContentFilteredError,
    ProviderError,
    ProviderGateway,
    ProviderHTTPError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from app.services.providers.anthropic import (
    AnthropicAdapter,
    parse_response as parse_anthropic_response,
    translate_messages as translate_anthropic_messages,
    translate_tools as translate_anthropic_tools,
)
from app.services.providers.circuit import CLOSED, HALF_OPEN, OPEN
from app.services.providers.gemini import (
    parse_response as parse_gemini_response,
    translate_messages as translate_gemini_messages,
    translate_tools as translate_gemini_tools,
)

SECRET = "sk-UNITTEST-NEVER-LOG-THIS-9f3a"
REQ = ChatRequest(
    messages=[{"role": "user", "content": "hi"}], model="arbitrary-model-id", max_tokens=8
)


def _transport(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _anthropic_response(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "msg_test",
            "content": [
                {"type": "text", "text": "Hello"},
                {
                    "type": "tool_use",
                    "id": "tu_1",
                    "name": "lookup",
                    "input": {"q": " Paris "},
                },
            ],
            "usage": {
                "input_tokens": 17,
                "output_tokens": 5,
                "cache_read_input_tokens": 4,
            },
        },
    )


# ---------------------------------------------------------------------------
# Anthropic Messages API
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_anthropic_message_and_tool_translation_roundtrip():
    request = ChatRequest(
        messages=[
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Weather in Paris?"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "lookup", "arguments": '{"q":"Paris"}'},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call_1", "content": "18C"},
        ],
        model="any-model",
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "lookup",
                    "description": "Look up weather",
                    "parameters": {"type": "object", "properties": {"q": {"type": "string"}}},
                },
            }
        ],
    )
    system, messages = translate_anthropic_messages(request.messages)
    assert system == "Be brief."
    assert messages[0] == {"role": "user", "content": "Weather in Paris?"}
    tool_use = messages[1]["content"][0]
    assert tool_use["type"] == "tool_use" and tool_use["name"] == "lookup"
    assert tool_use["input"] == {"q": "Paris"}
    assert messages[2]["role"] == "user"
    assert messages[2]["content"][0]["type"] == "tool_result"
    assert messages[2]["content"][0]["tool_use_id"] == "call_1"
    assert translate_anthropic_tools(request.tools)[0]["input_schema"]["type"] == "object"

    # Round-trip a provider tool_use response back into a follow-up request.
    content, calls, usage = parse_anthropic_response(
        {
            "content": [{"type": "tool_use", "id": "tu_9", "name": "lookup", "input": {"q": "Rome"}}],
            "usage": {"input_tokens": 3, "output_tokens": 2},
        }
    )
    assert content == "" and calls[0]["function"]["name"] == "lookup"
    assert json.loads(calls[0]["function"]["arguments"]) == {"q": "Rome"}
    assert usage["input_tokens"] == 3
    _, followup = translate_anthropic_messages(
        [{"role": "assistant", "content": None, "tool_calls": calls}]
    )
    assert followup[0]["content"][0]["type"] == "tool_use"


@pytest.mark.mock
def test_anthropic_chat_maps_content_tools_and_usage(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _anthropic_response(request)

    adapter = AnthropicAdapter(api_key=SECRET, client=_transport(handler))
    response = asyncio.run(adapter.chat(REQ))
    assert str(seen[0].url) == "https://api.anthropic.com/v1/messages"
    assert seen[0].headers["x-api-key"] == SECRET
    payload = json.loads(seen[0].content)
    assert payload["model"] == "arbitrary-model-id" and payload["max_tokens"] == 8
    assert response.content == "Hello"
    assert response.input_tokens == 17 and response.output_tokens == 5
    assert response.cached_tokens == 4
    assert response.cost_usd is None  # never infer a price from a model name
    assert json.loads(response.tool_calls[0]["function"]["arguments"]) == {"q": " Paris "}


@pytest.mark.mock
def test_anthropic_stream_sse_accumulates_text_tool_input_and_usage():
    body = (
        'event: message_start\ndata: {"type":"message_start","message":{"usage":'
        '{"input_tokens":11,"cache_read_input_tokens":3}}}\n\n'
        'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
        '"delta":{"type":"text_delta","text":"Hi"}}\n\n'
        'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
        '"delta":{"type":"text_delta","text":" there"}}\n\n'
        'event: content_block_start\ndata: {"type":"content_block_start","index":1,'
        '"content_block":{"type":"tool_use","id":"tu_2","name":"lookup","input":{}}}\n\n'
        'event: content_block_delta\ndata: {"type":"content_block_delta","index":1,'
        '"delta":{"type":"input_json_delta","partial_json":"{\\"q\\":\\"Rome\\"}"}}\n\n'
        'event: message_delta\ndata: {"type":"message_delta","usage":{"output_tokens":7}}\n\n'
        'event: message_stop\ndata: {"type":"message_stop"}\n\n'
    )
    adapter = AnthropicAdapter(
        api_key=SECRET,
        client=_transport(lambda request: httpx.Response(200, text=body)),
    )
    response = asyncio.run(adapter.chat(ChatRequest(messages=REQ.messages, model=REQ.model, stream=True)))
    assert response.content == "Hi there"
    assert (response.input_tokens, response.output_tokens, response.cached_tokens) == (11, 7, 3)
    assert response.tool_calls[0]["id"] == "tu_2"
    assert json.loads(response.tool_calls[0]["function"]["arguments"]) == {"q": "Rome"}


@pytest.mark.mock
@pytest.mark.parametrize(
    "status, expected",
    [
        (429, ProviderRateLimitError),
        (500, ProviderHTTPError),
        (504, ProviderTimeoutError),
    ],
)
def test_anthropic_error_normalization(status, expected):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"type": "error", "error": {"type": "overloaded_error"}})

    adapter = AnthropicAdapter(api_key=SECRET, max_retries=1, client=_transport(handler))
    with pytest.raises(expected) as exc:
        asyncio.run(adapter.chat(REQ))
    assert SECRET not in str(exc.value)


@pytest.mark.mock
def test_anthropic_timeout_and_connection_errors_are_normalized():
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    adapter = AnthropicAdapter(api_key=SECRET, client=_transport(boom))
    with pytest.raises(ProviderConnectionError):
        asyncio.run(adapter.chat(REQ))

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow")

    adapter = AnthropicAdapter(api_key=SECRET, client=_transport(slow))
    with pytest.raises(ProviderTimeoutError):
        asyncio.run(adapter.chat(REQ))


# ---------------------------------------------------------------------------
# Gemini generateContent
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_gemini_translation_system_instruction_and_function_calls():
    request = ChatRequest(
        messages=[
            {"role": "system", "content": "Be concise."},
            {"role": "user", "content": "Look up Paris"},
            {
                "role": "assistant",
                "content": "one moment",
                "tool_calls": [
                    {"id": "gc_1", "function": {"name": "lookup", "arguments": '{"q":"Paris"}'}}
                ],
            },
            {"role": "tool", "tool_call_id": "gc_1", "content": "18C"},
        ],
        model="models/arbitrary-gemini",
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "lookup",
                    "parameters": {
                        "type": "object",
                        "properties": {"q": {"type": "string"}, "n": {"type": "integer"}},
                    },
                },
            }
        ],
    )
    system, contents = translate_gemini_messages(request.messages)
    assert system == "Be concise."
    assert contents[0] == {"role": "user", "parts": [{"text": "Look up Paris"}]}
    assert contents[1]["role"] == "model"
    assert contents[1]["parts"][1]["functionCall"]["name"] == "lookup"
    assert contents[2]["parts"][0]["functionResponse"]["name"] == "lookup"
    assert contents[2]["parts"][0]["functionResponse"]["id"] == "gc_1"

    declarations = translate_gemini_tools(request.tools)[0]["functionDeclarations"]
    assert declarations[0]["parameters"]["type"] == "OBJECT"
    assert declarations[0]["parameters"]["properties"]["n"]["type"] == "INTEGER"

    content, calls, usage = parse_gemini_response(
        {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "done"},
                            {"functionCall": {"name": "lookup", "args": {"q": "Rome"}, "id": "gc_2"}},
                        ]
                    },
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {"promptTokenCount": 6, "candidatesTokenCount": 2, "cachedContentTokenCount": 1},
        }
    )
    assert content == "done" and calls[0]["id"] == "gc_2"
    assert usage["cachedContentTokenCount"] == 1


@pytest.mark.mock
def test_gemini_chat_maps_usage_and_does_not_duplicate_models_prefix():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "ok"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 9,
                    "candidatesTokenCount": 4,
                    "cachedContentTokenCount": 2,
                },
            },
        )

    adapter = GeminiAdapter(api_key=SECRET, client=_transport(handler))
    response = asyncio.run(
        adapter.chat(ChatRequest(messages=REQ.messages, model="models/arbitrary-gemini", max_tokens=8))
    )
    assert str(seen[0].url).endswith("/models/arbitrary-gemini:generateContent")
    assert seen[0].headers["x-goog-api-key"] == SECRET
    assert json.loads(seen[0].content)["generationConfig"]["maxOutputTokens"] == 8
    assert response.content == "ok"
    assert (response.input_tokens, response.output_tokens, response.cached_tokens) == (9, 4, 2)
    assert response.cost_usd is None


@pytest.mark.mock
@pytest.mark.parametrize(
    "payload",
    [
        {"promptFeedback": {"blockReason": "SAFETY"}, "candidates": []},
        {
            "candidates": [
                {
                    "content": {"parts": [{"text": "blocked"}]},
                    "finishReason": "SAFETY",
                    "safetyRatings": [{"category": "HARM_CATEGORY_HARASSMENT", "blocked": True}],
                }
            ]
        },
    ],
)
def test_gemini_safety_blocks_raise_content_filtered_error(payload):
    adapter = GeminiAdapter(
        api_key=SECRET,
        client=_transport(lambda request: httpx.Response(200, json=payload)),
    )
    with pytest.raises(ProviderContentFilteredError):
        asyncio.run(adapter.chat(REQ))


@pytest.mark.mock
def test_gemini_stream_sse_accumulates_text_and_usage():
    body = (
        'data: {"candidates":[{"content":{"parts":[{"text":"a"}]}}],'
        '"usageMetadata":{"promptTokenCount":5}}\n\n'
        'data: {"candidates":[{"content":{"parts":[{"text":"b"}]}}],'
        '"usageMetadata":{"candidatesTokenCount":2}}\n\n'
        "data: [DONE]\n\n"
    )
    adapter = GeminiAdapter(
        api_key=SECRET,
        client=_transport(lambda request: httpx.Response(200, text=body)),
    )
    response = asyncio.run(adapter.chat(ChatRequest(messages=REQ.messages, model="arbitrary", stream=True)))
    assert response.content == "ab"
    assert (response.input_tokens, response.output_tokens) == (5, 2)


# ---------------------------------------------------------------------------
# First-party OpenAI + OpenRouter/local profiles
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_openai_adapter_uses_chat_completions_and_env_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "fine", "tool_calls": None}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "cached_tokens": 1},
            },
        )

    adapter = OpenAIAdapter(client=_transport(handler))
    response = asyncio.run(adapter.chat(REQ))
    assert str(seen[0].url) == "https://api.openai.com/v1/chat/completions"
    assert seen[0].headers["Authorization"] == f"Bearer {SECRET}"
    assert response.content == "fine"
    assert (response.input_tokens, response.output_tokens, response.cached_tokens) == (3, 2, 1)
    assert adapter.provider_type == "openai"


@pytest.mark.mock
def test_openrouter_config_profile_is_openai_compatible(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)
    seen: list[httpx.Request] = []
    client = _transport(
        lambda request: (
            seen.append(request),
            httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "routed"}}],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 1},
                },
            ),
        )[1]
    )
    gateway = ProviderGateway(
        configs={
            "openrouter": {
                "type": "openai-compatible",  # hyphen alias maps to openai_compatible
                "base_url": "https://openrouter.ai/api/v1",
                "api_key_env": "OPENROUTER_API_KEY",
                "client": client,
            }
        }
    )
    assert gateway.is_enabled("openrouter")
    response = asyncio.run(gateway.chat("openrouter", REQ))
    assert response.content == "routed"
    assert str(seen[0].url) == "https://openrouter.ai/api/v1/chat/completions"
    assert seen[0].headers["Authorization"] == f"Bearer {SECRET}"
    assert json.loads(seen[0].content)["model"] == "arbitrary-model-id"  # no model list


@pytest.mark.mock
def test_local_profile_is_openai_compatible_with_private_host():
    seen: list[httpx.Request] = []
    client = _transport(
        lambda request: (
            seen.append(request),
            httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "local"}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                },
            ),
        )[1]
    )
    gateway = ProviderGateway(
        configs={
            "local": {
                "type": "openai_compatible",
                "base_url": "http://127.0.0.1:11434/v1",
                "api_key": "local-placeholder",
                "allow_private_hosts": True,
                "client": client,
            }
        }
    )
    response = asyncio.run(gateway.chat("local", REQ))
    assert response.content == "local"
    assert str(seen[0].url) == "http://127.0.0.1:11434/v1/chat/completions"


# ---------------------------------------------------------------------------
# Circuit breaker / gateway health
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_breaker_opens_after_five_consecutive_failures():
    clock = [1000.0]
    breaker = CircuitBreaker(failure_threshold=5, cooldown_s=60.0, clock=lambda: clock[0])
    for _ in range(4):
        breaker.record_failure("anthropic", latency_ms=10)
        assert breaker.is_allowed("anthropic")
    assert breaker.state("anthropic") == CLOSED
    breaker.record_failure("anthropic", latency_ms=10)
    assert breaker.state("anthropic") == OPEN
    assert breaker.is_allowed("anthropic") is False
    assert breaker.health("anthropic").consecutive_failures == 5
    assert breaker.health("anthropic").avg_latency_ms == pytest.approx(10.0)


@pytest.mark.mock
def test_breaker_half_open_single_probe_and_success_recovery():
    clock = [1000.0]
    breaker = CircuitBreaker(failure_threshold=5, cooldown_s=60.0, clock=lambda: clock[0])
    for _ in range(5):
        breaker.record_failure("gemini", latency_ms=20)
    assert not breaker.is_allowed("gemini")
    clock[0] += 59.0
    assert breaker.state("gemini") == OPEN
    clock[0] += 2.0
    assert breaker.state("gemini") == HALF_OPEN
    assert breaker.is_allowed("gemini") is True  # one probe
    assert breaker.is_allowed("gemini") is False  # no concurrent probe
    breaker.record_success("gemini", latency_ms=10)
    record = breaker.health("gemini")
    assert breaker.state("gemini") == CLOSED
    assert record.consecutive_failures == 0
    assert record.last_ok == clock[0]
    assert record.avg_latency_ms == pytest.approx((20 * 5 + 10) / 6)


@pytest.mark.mock
def test_breaker_half_open_failure_reopens_with_fresh_cooldown():
    clock = [500.0]
    breaker = CircuitBreaker(failure_threshold=2, cooldown_s=60.0, clock=lambda: clock[0])
    breaker.record_failure("openai")
    breaker.record_failure("openai")
    assert breaker.state("openai") == OPEN
    clock[0] += 61.0
    assert breaker.is_allowed("openai")
    breaker.record_failure("openai")
    assert breaker.state("openai") == OPEN
    assert breaker.health("openai").opened_at == clock[0]
    assert not breaker.is_allowed("openai")


class _FailingAdapter:
    """Minimal async adapter: always 503 (mock transport equivalent)."""

    provider_type = "mock"
    is_mock = False

    def __init__(self, status: int = 503):
        self.calls = 0
        self.status = status

    async def list_models(self):
        return []

    async def chat(self, request):
        self.calls += 1
        raise ProviderHTTPError(self.status, "provider unavailable")

    async def health_check(self):
        return True


@pytest.mark.mock
def test_gateway_skips_open_provider_and_preserves_fallback_chain():
    clock = [1000.0]
    primary = _FailingAdapter()

    class _Success:
        provider_type = "mock"
        is_mock = True

        async def chat(self, request):
            from app.services.providers import ChatResponse

            return ChatResponse(content="fallback", input_tokens=1, output_tokens=1, latency_ms=3)

        async def health_check(self):
            return True

        async def list_models(self):
            return []

    gateway = ProviderGateway(clock=lambda: clock[0])
    gateway.register_adapter("primary", primary, fallback_provider_ids=["secondary"])
    gateway.register_adapter("secondary", _Success())

    for _ in range(5):
        response = asyncio.run(gateway.chat("primary", REQ))
        assert response.content == "fallback"
    assert gateway.breaker.state("primary") == OPEN
    assert primary.calls == 5

    response = asyncio.run(gateway.chat("primary", REQ))
    assert response.content == "fallback"
    assert gateway.last_provider_id == "secondary"
    assert primary.calls == 5  # no sixth call to an open circuit


@pytest.mark.mock
def test_gateway_records_success_outcomes_and_usage():
    class _Ok:
        provider_type = "mock"
        is_mock = False

        async def chat(self, request):
            from app.services.providers import ChatResponse

            return ChatResponse(content="ok", input_tokens=4, output_tokens=2, latency_ms=12.5)

        async def health_check(self):
            return True

        async def list_models(self):
            return []

    gateway = ProviderGateway()
    gateway.register_adapter("ok", _Ok())
    response = asyncio.run(gateway.chat("ok", REQ))
    assert response.content == "ok"
    assert gateway.last_provider_id == "ok"
    assert len(gateway.usage_records) == 1
    assert gateway.usage_records[0].provider_id == "ok"
    record = gateway.breaker.health("ok")
    assert record.consecutive_failures == 0
    assert record.avg_latency_ms == pytest.approx(12.5)
    assert record.last_ok is not None


@pytest.mark.mock
def test_gateway_disabled_without_credentials_has_explicit_reason():
    gateway = ProviderGateway(
        configs={
            "anthropic_config": {"type": "anthropic", "base_url": "https://api.anthropic.com/v1"},
            "gemini_config": {"type": "gemini"},
            "openai_config": {"type": "openai"},
            "mock_ok": {"type": "mock"},
        }
    )
    for provider_id in ("anthropic_config", "gemini_config", "openai_config"):
        assert not gateway.is_enabled(provider_id)
        assert "missing credential" in gateway.disabled_reason(provider_id)
    assert gateway.is_enabled("mock_ok")  # mocks require no credential
    with pytest.raises(ProviderError) as exc:
        asyncio.run(gateway.chat("anthropic_config", REQ))
    assert "missing credential" in str(exc.value)
    assert SECRET not in str(exc.value)


@pytest.mark.mock
def test_injected_adapter_and_four_xx_do_not_trigger_credential_disable():
    gateway = ProviderGateway(configs={"p1": {"type": "mock", "enabled": True}})
    assert gateway.is_enabled("p1")
    primary = _FailingAdapter(status=401)
    gateway.register_adapter("p1", primary, fallback_provider_ids=[])
    assert gateway.is_enabled("p1")  # injected adapter, no config key needed
    with pytest.raises(ProviderHTTPError) as exc:
        asyncio.run(gateway.chat("p1", REQ))
    assert exc.value.status_code == 401  # 4xx is never retried via fallback
    assert gateway.breaker.health("p1").consecutive_failures == 1


@pytest.mark.mock
def test_no_api_key_is_ever_logged(caplog):
    adapters = [
        AnthropicAdapter(api_key=SECRET, client=_transport(lambda r: httpx.Response(401, json={}))),
        GeminiAdapter(api_key=SECRET, client=_transport(lambda r: httpx.Response(401, json={}))),
        OpenAIAdapter(api_key=SECRET, client=_transport(lambda r: httpx.Response(401, json={}))),
    ]
    with caplog.at_level(logging.INFO):
        for adapter in adapters:
            logging.getLogger("test_providers2").info("adapter=%s", adapter)
            with pytest.raises(ProviderHTTPError) as exc:
                asyncio.run(adapter.chat(REQ))
            logging.getLogger("test_providers2").error("failed: %s", exc.value)
        gateway = ProviderGateway(
            configs={"x": {"type": "anthropic", "api_key": SECRET}},
        )
        logging.getLogger("test_providers2").info("gateway=%s config=%s", gateway, gateway._configs["x"])
    assert SECRET not in caplog.text
    for adapter in adapters:
        assert SECRET not in repr(adapter)
    assert SECRET not in repr(gateway._configs["x"])
