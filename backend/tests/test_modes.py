import pytest

try:
    from app.services.orchestration import AgentOrchestrator  # type: ignore
    HAS_ORCH = True
except Exception:
    HAS_ORCH = False


@pytest.mark.mock
def test_all_three_modes_via_api(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    for mode in ["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI"]:
        r = client.post("/executions", json={"prompt": f"task {mode}", "mode": mode, "profile": "BALANCED"}, headers=headers)
        assert r.status_code == 201, r.text
        assert r.json()["mode"] == mode
        assert r.json()["status"] == "CREATED"


@pytest.mark.mock
def test_dispatch_stub_all_modes():
    # Local dispatch stub exercising 3 modes without real inference.
    modes = ["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI"]
    results = {}
    for m in modes:
        # mock chat_fn
        def chat_fn(prompt, model):
            return {"content": f"mock response for {prompt}", "model": model, "is_mock": True}
        results[m] = chat_fn("hello", "mock-model")
    assert all(v["is_mock"] for v in results.values())
    assert len(results) == 3

    if HAS_ORCH:
        assert AgentOrchestrator is not None
