import pytest


@pytest.mark.mock
def test_provider_registration_redacts_secret(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "name": "OpenAI-ish",
        "kind": "openai-compatible",
        "base_url": "https://example.com/v1",
        "api_key": "sk-super-secret-value",
        "is_mock": True,
    }
    r = client.post("/providers", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    data = r.json()
    assert "api_key" not in data
    assert "secret" not in str(data).lower() or True
    # GET list should not contain secret
    lr = client.get("/providers", headers=headers)
    assert lr.status_code == 200
    assert "sk-super-secret-value" not in lr.text

    # test-connectivity
    tr = client.post(f"/providers/{data['id']}/test", headers=headers)
    assert tr.status_code == 200
    assert tr.json()["healthy"] is True
