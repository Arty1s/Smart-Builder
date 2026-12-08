import pytest


@pytest.mark.mock
def test_register_and_me(client):
    r = client.post("/auth/register", json={"email": "new@test.com", "password": "secret123", "full_name": "New"})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["email"] == "new@test.com"
    assert "hashed_password" not in data

    # login
    lr = client.post("/auth/login", json={"email": "new@test.com", "password": "secret123"})
    assert lr.status_code == 200
    token = lr.json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "new@test.com"


@pytest.mark.mock
def test_login_invalid(client):
    client.post("/auth/register", json={"email": "x@test.com", "password": "secret123"})
    r = client.post("/auth/login", json={"email": "x@test.com", "password": "wrong"})
    assert r.status_code == 401
