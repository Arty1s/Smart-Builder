"""Public landing-page endpoints: routing preview, free trial, stats."""

from __future__ import annotations

import pytest

from app.api import public as public_api
from app.models import Model, ModelCapability, ModelPricing, Provider
from app.services.rate_limit import reset_rate_limits


@pytest.fixture(autouse=True)
def _fresh_limits(monkeypatch):
    reset_rate_limits()
    public_api._free_cache.update(at=0.0, ids=set())
    public_api._stats_cache.update(at=0.0, data=None)
    for k in ("TRIAL_API_KEY", "OPENCODE_API_KEY", "TRIAL_MODELS", "TRIAL_DAILY_CAP", "TRIAL_PER_VISITOR_PER_DAY"):
        monkeypatch.delenv(k, raising=False)
    yield
    reset_rate_limits()


def _seed(db, name="Acme AI", model="acme-pro", mock=False):
    p = Provider(name=name, kind="openai-compatible", is_enabled=True, is_healthy=True, is_mock=mock)
    db.add(p)
    db.flush()
    m = Model(provider_id=p.id, name=model, is_enabled=True, is_verified=True, context_window=128000)
    db.add(m)
    db.flush()
    db.add(ModelCapability(model_id=m.id, capability="coding"))
    db.add(ModelPricing(model_id=m.id, input_cost_per_1m=1.0, output_cost_per_1m=2.0, currency="USD"))
    db.commit()


def test_route_returns_real_analysis_without_models(client):
    r = client.post("/public/route", json={"prompt": "Refactor my checkout service and add unit tests"})
    assert r.status_code == 200
    body = r.json()
    assert body["category"]
    assert body["mode"]
    assert body["candidate_count"] == 0
    assert body["models"] == []


def test_route_ranks_registered_models_and_hides_mocks(client, db_session):
    _seed(db_session)
    _seed(db_session, name="Mocky", model="mock-1", mock=True)
    r = client.post("/public/route", json={"prompt": "Write a Python function that parses CSV files"})
    assert r.status_code == 200
    body = r.json()
    assert body["candidate_count"] == 1
    names = [m["model"] for m in body["models"]]
    assert "mock-1" not in names


def test_route_rejects_empty_prompt(client):
    assert client.post("/public/route", json={"prompt": "  "}).status_code == 422


def test_try_unavailable_without_key(client):
    r = client.post("/public/try", json={"prompt": "Plan a product launch"})
    assert r.status_code == 503
    assert r.json()["detail"] == "trial_unavailable"


def test_try_refuses_priced_models(client, monkeypatch):
    monkeypatch.setenv("TRIAL_API_KEY", "k")
    monkeypatch.setenv("TRIAL_MODELS", "paid-model")

    async def free(_base):
        return {"big-pickle"}

    monkeypatch.setattr(public_api, "_free_model_ids", free)
    r = client.post("/public/try", json={"prompt": "Plan a product launch"})
    assert r.status_code == 503


def test_try_answers_with_free_model_and_caps_per_visitor(client, monkeypatch):
    monkeypatch.setenv("TRIAL_API_KEY", "k")
    monkeypatch.setenv("TRIAL_MODELS", "big-pickle")
    monkeypatch.setenv("TRIAL_PER_VISITOR_PER_DAY", "1")

    async def free(_base):
        return {"big-pickle"}

    class _Res:
        content = "## Plan\n- step one"

    async def chat(self, req):
        assert req.model == "big-pickle"
        assert req.max_tokens == public_api.TRIAL_MAX_TOKENS
        return _Res()

    monkeypatch.setattr(public_api, "_free_model_ids", free)
    from app.services.providers import openai_compatible

    monkeypatch.setattr(openai_compatible.OpenAICompatibleAdapter, "chat", chat)
    r = client.post("/public/try", json={"prompt": "Plan a product launch"})
    assert r.status_code == 200
    assert r.json() == {"model": "big-pickle", "answer": "## Plan\n- step one", "free": True}
    assert client.post("/public/try", json={"prompt": "Plan another launch"}).status_code == 429


def test_stats_lists_real_providers_only(client, db_session):
    _seed(db_session)
    _seed(db_session, name="Mocky", model="mock-1", mock=True)
    r = client.get("/public/stats")
    assert r.status_code == 200
    body = r.json()
    assert body["providers"] == ["Acme AI"]
    assert body["model_count"] == 1
    assert body["median_saving_pct"] is None  # not enough receipts yet


def test_visitor_ip_trusts_proxy_headers_only_from_private_peer():
    class _C:
        def __init__(self, host):
            self.host = host

    class _R:
        def __init__(self, host, headers):
            self.client = _C(host)
            self.headers = headers

    assert public_api.visitor_ip(_R("127.0.0.1", {"x-forwarded-for": "9.9.9.9, 1.2.3.4"})) == "1.2.3.4"
    assert public_api.visitor_ip(_R("172.18.0.1", {"cf-connecting-ip": "5.6.7.8"})) == "5.6.7.8"
    assert public_api.visitor_ip(_R("8.8.8.8", {"x-forwarded-for": "1.2.3.4"})) == "8.8.8.8"
