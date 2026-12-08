import pytest


@pytest.mark.mock
def test_budget_negative_rejected(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.post("/executions", json={"prompt": "hi", "mode": "SINGLE", "budget": -5}, headers=headers)
    assert r.status_code == 400, r.text


@pytest.mark.mock
def test_budget_enforcement_positive_ok(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.post("/executions", json={"prompt": "hi", "mode": "SINGLE", "budget": 10}, headers=headers)
    assert r.status_code == 201, r.text
