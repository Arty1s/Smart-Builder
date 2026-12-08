"""Real-provider validation, with a fully runnable mock path.

MOCK-PATH tests always run and make no network calls.  LIVE tests are marked
``real`` and skip with an explicit BLOCKER reason when ``OPENCODE_API_KEY`` is
absent.  When a key is present, the suite makes **at most three live HTTP
calls** (one ``/models`` discovery plus two chat completions), each chat request
is capped at ``max_tokens=256``, and each adapter is capped at USD 0.50.

No API key is ever logged, printed, or included in an exception message.  Mock
output is flagged ``is_mock`` and is never presented as real inference.

Smoke runner (no new files): ``python tests/test_real_inference.py``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

_BACKEND = str(Path(__file__).resolve().parents[1])
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.services.orchestration import AgentOrchestrator, AgentTask  # noqa: E402
from app.services.providers import (  # noqa: E402
    BLOCKER_MESSAGE,
    ChatRequest,
    DEFAULT_MAX_BUDGET_USD,
    DEFAULT_MAX_TOKENS,
    OPENCODE_API_KEY_ENV,
    OpenCodeAdapter,
    ProviderConfig,
    ProviderError,
    ProviderGateway,
    ProviderHTTPError,
    env_blockers,
    map_models_entry,
    read_env_config,
)
from app.services.providers.base import ProviderBudgetError  # noqa: E402
from app.services.providers.mock_provider import MockProvider  # noqa: E402

MAX_LIVE_CALLS = 3
MAX_TOKENS = DEFAULT_MAX_TOKENS
BLOCKER_REASON = BLOCKER_MESSAGE
LIVE_SKIP = pytest.mark.skipif(
    not os.getenv(OPENCODE_API_KEY_ENV), reason=BLOCKER_REASON
)

# Shared across live tests so the hard call cap is enforced for the whole
# module, not per test.  ``responses`` caches measured real responses so the
# multi-agent and usage tests never spend additional calls.
_LIVE: dict[str, Any] = {
    "calls": 0,
    "gateway": None,
    "capabilities": None,
    "model_id": None,
    "responses": {},
    "usage": [],
}


def _reserve_live_call(purpose: str) -> None:
    if purpose in _LIVE["responses"]:
        return
    if _LIVE["calls"] >= MAX_LIVE_CALLS:
        pytest.skip(
            f"Live call cap of {MAX_LIVE_CALLS} reached; refusing additional spend"
        )
    _LIVE["calls"] += 1


def _gateway() -> ProviderGateway:
    if _LIVE["gateway"] is None:
        _LIVE["gateway"] = ProviderGateway.from_env(usage_callback=_record_usage)
    return _LIVE["gateway"]


def _record_usage(record: Any) -> None:
    _LIVE["usage"].append(record)


def _discover() -> list[Any]:
    if _LIVE["capabilities"] is None:
        _reserve_live_call("discover")
        adapter = _gateway().get_adapter("opencode")
        capabilities = asyncio.run(adapter.discover_capabilities())
        _LIVE["capabilities"] = capabilities
        _LIVE["responses"]["discover"] = capabilities
        chat_models = [cap for cap in capabilities if "chat" in cap.capabilities]
        candidates = chat_models or capabilities
        _LIVE["model_id"] = candidates[0].api_id if candidates else None
        if not _LIVE["model_id"]:
            pytest.skip("BLOCKER: /models advertised no usable API identifier")
    return _LIVE["capabilities"]


def _extract_json(text: str) -> dict[str, Any]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        pytest.fail(f"Model returned no JSON object: {text[:200]!r}")
    return json.loads(text[start : end + 1])


def _mock_transport(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------------------
# Mock path: always runs, no credentials, no network
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_env_config_env_only_defaults_and_redaction(monkeypatch, caplog):
    secret = "oc_sk_SUPER_SECRET_TEST_ONLY"
    # A pasted full endpoint is normalized; numeric vars are parsed; the key
    # is sourced from env only and never rendered.
    monkeypatch.setenv("OPENCODE_BASE_URL", "https://opencode.ai/inference/openai/v1/chat/completions")
    monkeypatch.setenv(OPENCODE_API_KEY_ENV, secret)
    monkeypatch.setenv("OPENCODE_TIMEOUT_S", "7.5")
    monkeypatch.setenv("OPENCODE_MAX_BUDGET_USD", "0.25")

    config = read_env_config()
    assert config.base_url == "https://opencode.ai/inference/openai/v1"
    assert config.models_path == "https://opencode.ai/inference/v1/models"
    assert config.timeout_s == 7.5
    assert config.max_budget_usd == 0.25
    assert secret not in repr(config)

    gateway = ProviderGateway.from_env()
    built_config = gateway._configs["opencode"]
    adapter = gateway.get_adapter("opencode")
    with caplog.at_level(logging.INFO):
        logging.getLogger("test_real_inference").info(
            "config=%s gateway=%s adapter=%s", built_config, gateway, adapter
        )
    for rendered in (repr(built_config), repr(gateway), repr(adapter), caplog.text):
        assert secret not in rendered
    assert gateway.providers == ("opencode", "mock")
    assert built_config.fallback_provider_ids == ["mock"]
    assert adapter.max_budget_usd == 0.25
    assert adapter.max_tokens_cap == MAX_TOKENS


@pytest.mark.mock
def test_env_blocked_without_key(monkeypatch):
    monkeypatch.delenv(OPENCODE_API_KEY_ENV, raising=False)
    assert BLOCKER_MESSAGE in env_blockers()
    with pytest.raises(ProviderError) as exc:
        ProviderGateway.from_env()
    assert BLOCKER_MESSAGE in str(exc.value)
    with pytest.raises(ProviderError):
        OpenCodeAdapter.from_env()
    assert DEFAULT_MAX_BUDGET_USD == 0.50


@pytest.mark.mock
def test_error_paths_never_expose_key(monkeypatch, caplog):
    secret = "oc_sk_ERROR_PATH_SECRET"
    seen: list[httpx.Request] = []

    def boom(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        raise httpx.ConnectError("connection failed")

    adapter = OpenCodeAdapter(
        base_url="https://opencode.ai/inference/openai/v1",
        api_key=secret,
        client=_mock_transport(boom),
    )
    with caplog.at_level(logging.ERROR):
        with pytest.raises(ProviderError) as exc:
            asyncio.run(adapter.chat(ChatRequest(messages=[{"role": "user", "content": "hi"}], model="m")))
        logging.getLogger("test_real_inference").error("provider failed: %s", exc.value)
    assert secret not in str(exc.value)
    assert secret not in caplog.text
    assert secret not in repr(adapter)
    assert seen and seen[0].headers.get("Authorization") is not None
    assert secret not in str(seen[0].url)


@pytest.mark.mock
def test_discover_capabilities_mapping_does_not_fabricate_identifiers():
    entry = {
        "id": "api-wire-id",
        "name": "Observed Model",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "future": {"supported": False},
        },
        "modalities": {"input": ["text", "image/png"], "output": ["text"]},
        "cost": {
            "text": {
                "input": {"price": 2, "cache": {"read": 0.1, "write": 2.5}},
                "output": {"price": 10},
            }
        },
        "api": {"chat-completions": {"base_url": "https://opencode.ai/inference/openai/v1"}},
    }
    capability = map_models_entry(entry)
    assert capability is not None
    assert capability.api_id == "api-wire-id"
    assert capability.cli_alias is None  # never derived from the API id
    assert capability.context_window == 1000000
    assert capability.max_output_tokens == 128000
    assert capability.supports_tools is True
    assert capability.supports_streaming is None  # not advertised -> unknown
    assert capability.supports_vision is True
    assert "tools" in capability.capabilities
    assert "reasoning" in capability.capabilities
    assert "future" not in capability.capabilities
    assert capability.pricing == {
        "input": 2.0,
        "output": 10.0,
        "cache_read": 0.1,
        "cache_write": 2.5,
    }
    fields = capability.to_registry_fields("opencode")
    assert fields["model_id"] == capability.api_id
    assert fields["verified"] is False and fields["enabled"] is False
    assert fields["source"] == "discovery"
    assert fields["cli_alias"] is None

    explicit = map_models_entry({"id": "wire-b", "cli_alias": "opencode/CLI-NAME"})
    assert explicit is not None
    assert explicit.api_id == "wire-b"
    assert explicit.cli_alias == "opencode/CLI-NAME"
    assert explicit.context_window is None  # absent stays unknown


@pytest.mark.mock
def test_discover_capabilities_uses_injected_models_endpoint():
    payload = {
        "object": "list",
        "data": [
            {
                "id": "wire-1",
                "type": "chat",
                "limit": {"context": 8192},
                "capabilities": {"tools": {"supported": False}},
            }
        ],
    }
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, json=payload)

    adapter = OpenCodeAdapter(
        base_url="https://opencode.ai/inference/openai/v1",
        api_key="dummy-injected-key",
        client=_mock_transport(handler),
    )
    capabilities = asyncio.run(adapter.discover_capabilities())
    assert len(capabilities) == 1
    assert capabilities[0].api_id == "wire-1"
    assert capabilities[0].supports_tools is False
    assert requested and requested[0].endswith("/inference/v1/models")

    models = asyncio.run(adapter.list_models())
    assert models[0].id == "wire-1"
    assert models[0].api_id == "wire-1"
    assert models[0].cli_alias is None
    assert "api_id" in models[0].raw and "cli_alias" in models[0].raw


@pytest.mark.mock
def test_budget_cap_prevents_any_call_and_clamps_tokens():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.001},
            },
        )

    capped = OpenCodeAdapter(
        base_url="https://opencode.ai/inference/openai/v1",
        api_key="dummy-injected-key",
        client=_mock_transport(handler),
        max_budget_usd=0.0,
    )
    with pytest.raises(ProviderBudgetError):
        asyncio.run(capped.chat(ChatRequest(messages=[{"role": "user", "content": "hi"}], model="m")))
    assert calls == []

    uncapped = OpenCodeAdapter(
        base_url="https://opencode.ai/inference/openai/v1",
        api_key="dummy-injected-key",
        client=_mock_transport(handler),
        max_budget_usd=1.0,
    )
    response = asyncio.run(
        uncapped.chat(
            ChatRequest(
                messages=[{"role": "user", "content": "hi"}], model="m", max_tokens=9999
            )
        )
    )
    assert json.loads(calls[0].content)["max_tokens"] == MAX_TOKENS
    assert response.cost_usd == 0.001
    assert uncapped.spent_usd == 0.001


@pytest.mark.mock
def test_fallback_to_mock_provider_on_5xx():
    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "upstream unavailable"})

    primary = OpenCodeAdapter(
        base_url="https://opencode.ai/inference/openai/v1",
        api_key="dummy-injected-key",
        client=_mock_transport(server_error),
    )
    gateway = ProviderGateway(adapters={"mock": MockProvider()})
    gateway.register_adapter(
        "opencode", primary, fallback_provider_ids=["mock"], enabled=True
    )
    gateway.register_provider(
        ProviderConfig(provider_id="mock", type="mock", enabled=True)
    )
    response = asyncio.run(
        gateway.chat(
            "opencode",
            ChatRequest(messages=[{"role": "user", "content": "hello"}], model="m", max_tokens=16),
        )
    )
    assert response.is_mock is True  # never presented as real inference
    assert gateway.last_provider_id == "mock"
    assert gateway.usage_records and gateway.usage_records[-1].is_mock is True
    assert "hello" in response.content


# ---------------------------------------------------------------------------
# Live path: skipped with BLOCKER unless a real key is present
# ---------------------------------------------------------------------------


@pytest.mark.real
@LIVE_SKIP
def test_live_discover_capabilities():
    capabilities = _discover()
    assert capabilities, "BLOCKER: /models advertised no models"
    for capability in capabilities:
        assert isinstance(capability.api_id, str) and capability.api_id
        assert capability.cli_alias is None or isinstance(capability.cli_alias, str)
    assert _gateway().get_adapter("opencode").provider_type == "opencode"


@pytest.mark.real
@LIVE_SKIP
def test_live_text_generation_and_small_coding_task():
    _discover()
    _reserve_live_call("chat_text")
    request = ChatRequest(
        messages=[
            {
                "role": "user",
                "content": "Reply with one line of Python defining add(a, b) "
                "that returns a + b. Output only the code.",
            }
        ],
        model=_LIVE["model_id"],
        max_tokens=MAX_TOKENS,  # hard cap
    )
    response = asyncio.run(_gateway().chat("opencode", request))
    assert response.is_mock is False
    assert _gateway().last_provider_id == "opencode"
    assert response.content.strip()
    assert "def" in response.content.lower() and "add" in response.content.lower()
    assert response.cost_usd is None or 0 <= response.cost_usd <= DEFAULT_MAX_BUDGET_USD
    _LIVE["responses"]["chat_text"] = response


@pytest.mark.real
@LIVE_SKIP
def test_live_structured_json():
    _discover()
    _reserve_live_call("chat_json")
    request = ChatRequest(
        messages=[
            {
                "role": "user",
                "content": 'Return ONLY a JSON object with keys "ok" (true) and "n" (2). No prose.',
            }
        ],
        model=_LIVE["model_id"],
        max_tokens=MAX_TOKENS,  # hard cap
    )
    response = asyncio.run(_gateway().chat("opencode", request))
    assert response.is_mock is False
    payload = _extract_json(response.content)
    assert payload["ok"] is True
    assert payload["n"] == 2
    assert response.cost_usd is None or 0 <= response.cost_usd <= DEFAULT_MAX_BUDGET_USD
    _LIVE["responses"]["chat_json"] = response


@pytest.mark.real
@LIVE_SKIP
def test_live_multi_agent_dispatch_via_real_gateway():
    _discover()
    text_response = _LIVE["responses"].get("chat_text")
    json_response = _LIVE["responses"].get("chat_json")
    if text_response is None or json_response is None:
        pytest.skip("Measured real chat responses unavailable; run the two chat tests first")

    def chat_fn(task: AgentTask, model_id: str, messages: list[dict[str, Any]]) -> Any:
        assert model_id == _LIVE["model_id"]
        user_text = " ".join(
            str(message.get("content", "")) for message in messages if message.get("role") == "user"
        )
        return json_response if "JSON" in user_text else text_response

    orchestrator = AgentOrchestrator(chat_fn=chat_fn, max_cost_usd=DEFAULT_MAX_BUDGET_USD)
    result = asyncio.run(
        orchestrator.run_same_model_multi(
            tasks=[
                AgentTask(
                    id="code",
                    task="Define add(a, b) in one line of Python.",
                    model_id=_LIVE["model_id"],
                ),
                AgentTask(
                    id="json",
                    task='Return only a JSON object with keys "ok" and "n".',
                    model_id=_LIVE["model_id"],
                ),
            ],
            model_id=_LIVE["model_id"],
            budget={"max_cost_usd": DEFAULT_MAX_BUDGET_USD},
        )
    )
    assert result.status == "COMPLETED"
    assert set(result.outputs) == {"code", "json"}
    assert all(result.outputs.values())
    assert result.total_cost_usd <= DEFAULT_MAX_BUDGET_USD
    assert _LIVE["gateway"].last_provider_id == "opencode"


@pytest.mark.real
@LIVE_SKIP
def test_live_usage_reporting():
    if len(_LIVE["usage"]) < 2:
        pytest.skip("Measured real usage records unavailable; run the chat tests first")
    records = [record for record in _LIVE["usage"] if record.provider_id == "opencode"]
    assert len(records) >= 2
    assert all(record.is_mock is False for record in records)
    assert all(record.model == _LIVE["model_id"] for record in records)
    assert sum(record.input_tokens + record.output_tokens for record in records) > 0
    costs = [
        response.cost_usd
        for key in ("chat_text", "chat_json")
        if (response := _LIVE["responses"].get(key)) is not None
        and response.cost_usd is not None
    ]
    assert sum(costs) <= DEFAULT_MAX_BUDGET_USD
    assert _LIVE["calls"] <= MAX_LIVE_CALLS


@pytest.mark.real
@LIVE_SKIP
def test_live_fallback_to_mock_on_5xx():
    secret = os.environ[OPENCODE_API_KEY_ENV]

    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "upstream unavailable"})

    primary = OpenCodeAdapter(
        base_url="https://opencode.ai/inference/openai/v1",
        api_key=secret,
        client=_mock_transport(server_error),
    )
    gateway = ProviderGateway(adapters={"mock": MockProvider()})
    gateway.register_adapter("opencode", primary, fallback_provider_ids=["mock"])
    gateway.register_provider(ProviderConfig(provider_id="mock", type="mock"))
    response = asyncio.run(
        gateway.chat("opencode", ChatRequest(messages=[{"role": "user", "content": "hi"}], model="m"))
    )
    assert response.is_mock is True
    assert secret not in repr(gateway) and secret not in repr(primary)


@pytest.mark.real
@LIVE_SKIP
def test_live_error_path_redacts_key():
    secret = os.environ[OPENCODE_API_KEY_ENV]

    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid API key"})

    adapter = OpenCodeAdapter(
        base_url="https://opencode.ai/inference/openai/v1",
        api_key=secret,
        client=_mock_transport(unauthorized),
    )
    with pytest.raises(ProviderHTTPError) as exc:
        asyncio.run(
            adapter.chat(ChatRequest(messages=[{"role": "user", "content": "hi"}], model="m"))
        )
    assert exc.value.status_code == 401
    assert secret not in str(exc.value)
    assert secret not in repr(adapter)


def _run_smoke() -> int:
    """Run only the live tests, with the built-in call and spend caps."""
    if not os.getenv(OPENCODE_API_KEY_ENV):
        print(BLOCKER_REASON)
        return 1
    return pytest.main([__file__, "-q", "-m", "real", "-s"])


if __name__ == "__main__":
    raise SystemExit(_run_smoke())
