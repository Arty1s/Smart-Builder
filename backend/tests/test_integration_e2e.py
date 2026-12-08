"""End-to-end HTTP smoke test: register -> login -> project -> provider ->
discovery stub -> execution (SINGLE) -> cancel, plus tenant isolation and
credential redaction checks.

All provider calls are mock/stub based; no real provider or network is used.
"""

from __future__ import annotations

import asyncio

import pytest

from app.models import ProviderCredential, User

E2E_SECRET = "sk-e2e-do-not-leak-123456"


@pytest.mark.mock
def test_e2e_lifecycle_and_isolation(client, db_session):
    # --- register + login (user A) -----------------------------------------
    email_a = "e2e-a@example.com"
    password = "e2e-pass-123"
    reg = client.post(
        "/auth/register",
        json={"email": email_a, "password": password, "full_name": "E2E User A"},
    )
    assert reg.status_code == 201, reg.text
    user_a_id = reg.json()["id"]
    assert "password" not in reg.json()

    login = client.post("/auth/login", json={"email": email_a, "password": password})
    assert login.status_code == 200, login.text
    headers_a = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/auth/me", headers=headers_a).json()["id"] == user_a_id

    # health endpoint is public and works without a token
    assert client.get("/healthz").json() == {"status": "ok"}

    # Provider creation is admin-only; promote the registered user in the DB.
    # require_admin resolves the live user, so the existing token remains valid.
    user_a = db_session.get(User, user_a_id)
    user_a.is_admin = True
    db_session.commit()

    # --- project ------------------------------------------------------------
    created_project = client.post(
        "/projects",
        json={"name": "E2E project", "description": "created by the e2e test"},
        headers=headers_a,
    )
    assert created_project.status_code == 201, created_project.text
    project_id = created_project.json()["id"]
    assert any(
        p["id"] == project_id for p in client.get("/projects", headers=headers_a).json()
    )

    # --- mock provider + secret handling ------------------------------------
    created_provider = client.post(
        "/providers",
        json={
            "name": "E2E mock provider",
            "kind": "mock",
            "base_url": None,
            "api_key": E2E_SECRET,
            "is_mock": True,
            "is_enabled": True,
            "is_healthy": True,
            "extra": {"note": "mock", "api_key": E2E_SECRET},
        },
        headers=headers_a,
    )
    assert created_provider.status_code == 201, created_provider.text
    provider_id = created_provider.json()["id"]
    assert "api_key" not in created_provider.json()

    # secrets are absent/redacted on both GET endpoints, and stored encrypted
    listed = client.get("/providers", headers=headers_a)
    detail = client.get(f"/providers/{provider_id}", headers=headers_a)
    assert listed.status_code == 200 and detail.status_code == 200
    for response in (listed, detail):
        assert E2E_SECRET not in response.text
    assert "api_key" not in detail.json()
    body = detail.json()
    assert body["is_mock"] is True
    assert body["extra"]["api_key"] == "***"

    cred = (
        db_session.query(ProviderCredential)
        .filter(ProviderCredential.provider_id == provider_id)
        .one()
    )
    assert cred.encrypted_blob is not None
    assert E2E_SECRET.encode() not in bytes(cred.encrypted_blob)

    # --- discovery stub (mock adapter, no network) --------------------------
    from app.services.discovery import ModelDiscovery
    from app.services.providers.gateway import ProviderGateway
    from app.services.providers.mock_provider import MockProvider

    gateway = ProviderGateway(
        adapters={str(provider_id): MockProvider()},
        configs={str(provider_id): {"type": "mock", "enabled": True}},
    )
    discovery = ModelDiscovery(gateway, db_session)
    result = asyncio.run(discovery.discover_from_provider(str(provider_id)))
    assert result.errors == [], result.errors
    assert len(result.discovered) == 2
    assert all(getattr(row, "is_enabled", True) is False for row in result.discovered)
    assert all(getattr(row, "is_verified", True) is False for row in result.discovered)

    # --- execution SINGLE + cancel ------------------------------------------
    created_execution = client.post(
        "/executions",
        json={
            "prompt": "Say hello",
            "mode": "SINGLE",
            "profile": "BALANCED",
            "project_id": project_id,
        },
        headers=headers_a,
    )
    assert created_execution.status_code == 201, created_execution.text
    execution = created_execution.json()
    assert execution["status"] == "CREATED"
    assert execution["mode"] == "SINGLE"
    execution_id = execution["id"]

    cancelled = client.post(f"/executions/{execution_id}/cancel", headers=headers_a)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json() == {
        "id": execution_id,
        "status": "CANCELLED",
        "cancelled": True,
    }
    assert (
        client.get(f"/executions/{execution_id}", headers=headers_a).json()["status"]
        == "CANCELLED"
    )

    # --- tenant isolation: user B cannot see user A's resources -------------
    email_b = "e2e-b@example.com"
    reg_b = client.post(
        "/auth/register",
        json={"email": email_b, "password": password, "full_name": "E2E User B"},
    )
    assert reg_b.status_code == 201, reg_b.text
    login_b = client.post("/auth/login", json={"email": email_b, "password": password})
    assert login_b.status_code == 200, login_b.text
    headers_b = {"Authorization": f"Bearer {login_b.json()['access_token']}"}

    projects_b = client.get("/projects", headers=headers_b)
    assert projects_b.status_code == 200
    assert all(p["id"] != project_id for p in projects_b.json())
    assert client.get(f"/projects/{project_id}", headers=headers_b).status_code == 404
    assert client.get(f"/executions/{execution_id}", headers=headers_b).status_code == 404
    assert client.get(f"/providers/{provider_id}", headers=headers_b).status_code == 404

    # Clear any cookie-based auth established by earlier logins so the
    # following requests are truly unauthenticated (HY4-Sec cookie transport).
    client.cookies.clear()

    # --- JWT is required on every API router --------------------------------
    for path in (
        "/projects",
        "/conversations",
        "/providers",
        "/models",
        "/executions",
        "/admin/entitlements",
        "/auth/me",
    ):
        assert client.get(path).status_code in (401, 403), path
