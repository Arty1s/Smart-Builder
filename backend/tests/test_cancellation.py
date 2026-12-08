import pytest


@pytest.mark.mock
def test_cancellation_flag(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.post("/executions", json={"prompt": "cancel me", "mode": "SINGLE"}, headers=headers)
    assert r.status_code == 201
    eid = r.json()["id"]
    cr = client.post(f"/executions/{eid}/cancel", headers=headers)
    assert cr.status_code == 200
    assert cr.json()["cancelled"] is True
    assert cr.json()["status"] == "CANCELLED"

    detail = client.get(f"/executions/{eid}", headers=headers)
    assert detail.json()["status"] == "CANCELLED"
