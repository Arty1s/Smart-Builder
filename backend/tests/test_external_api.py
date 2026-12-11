"""External API v1, API keys, scopes, tenant isolation and body limits."""
from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import router as auth_router
from app.api.keys import router as keys_router
from app.api.v1 import router as v1_router
from app.core.body_limit import BodyLimitMiddleware, setup_body_limit
from app.core.deps import get_db, reset_rate_limits
from app.core.security import hash_password
from app.db import SessionLocal
from app.models import (
    Artifact,
    Entitlement,
    Organization,
    OrganizationMember,
    Tier,
    User,
)
from app.services import api_keys as key_service

pytestmark = pytest.mark.mock


@pytest.fixture(autouse=True)
def _clean_limiters():
    reset_rate_limits()
    yield
    reset_rate_limits()


@pytest.fixture
def api_client():
    """Standalone app: main.py is wired by the coordinator, not by this team."""
    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(keys_router)
    app.include_router(v1_router)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _make_user(email: str, *, tier: Tier = Tier.ULTRA):
    db = SessionLocal()
    try:
        slug = email.split("@")[0].replace(".", "-")
        org = Organization(name=slug, slug=slug, is_active=True)
        db.add(org)
        db.flush()
        user = User(
            email=email,
            hashed_password=hash_password("passw0rd"),
            full_name=slug,
            is_active=True,
            is_admin=False,
            organization_id=org.id,
        )
        db.add(user)
        db.flush()
        org.owner_id = user.id
        db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
        db.add(
            Entitlement(
                organization_id=org.id,
                user_id=user.id,
                tier=tier,
                allowed_modes=["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"],
                limits={},
            )
        )
        db.commit()
        # Return plain ids - ORM instances would be detached after close().
        return int(org.id), int(user.id)
    finally:
        db.close()


def _login(client, email: str) -> dict[str, str]:
    response = client.post(
        "/auth/login", json={"email": email, "password": "passw0rd"}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_key_via_api(client, headers: dict[str, str], name="k", scopes=None):
    payload: dict[str, Any] = {"name": name}
    if scopes is not None:
        payload["scopes"] = scopes
    response = client.post("/keys", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _v1(secret: str) -> dict[str, str]:
    return {"X-API-Key": secret}


# ---------------------------------------------------------------------------
# Key lifecycle / secret handling
# ---------------------------------------------------------------------------
def test_create_key_shows_secret_once_and_list_hides_it(api_client):
    _make_user("keys-once@test.com")
    headers = _login(api_client, "keys-once@test.com")
    data = _create_key_via_api(api_client, headers, "prod", ["read", "execute"])

    secret = data["secret"]
    assert secret.startswith("sk_live_")
    assert len(secret) == len("sk_live_") + 43
    assert data["key_prefix"] == secret[:12]
    assert data["scopes"] == ["read", "execute"]

    listed = api_client.get("/keys", headers=headers)
    assert listed.status_code == 200, listed.text
    for item in listed.json():
        assert "secret" not in item
        assert "key_hash" not in item
        assert item["key_prefix"] == secret[:12]

    db = SessionLocal()
    try:
        row = db.execute(key_service.select(key_service.api_keys)).mappings().first()
        assert row["key_hash"] == hashlib.sha256(secret.encode()).hexdigest()
        assert secret not in str(dict(row))
    finally:
        db.close()


def test_verify_key_works_and_digest_comparison_rejects_wrong_secret():
    org_id, user_id = _make_user("verify-key@test.com")
    db = SessionLocal()
    try:
        issued = key_service.create_key(
            db, organization_id=org_id, user_id=user_id, name="svc"
        )
        assert key_service.verify_key(db, issued.secret) is not None
        assert key_service.verify_key(db, "sk_live_wrong") is None
        assert key_service.verify_key(db, None) is None
        assert issued.secret[:12] == issued.record.key_prefix
        assert hashlib.sha256(issued.secret.encode()).hexdigest() != issued.secret
    finally:
        db.close()


def test_revoked_key_is_rejected_by_v1(api_client):
    _make_user("revoked-key@test.com")
    headers = _login(api_client, "revoked-key@test.com")
    data = _create_key_via_api(api_client, headers)
    assert api_client.get("/api/v1/executions", headers=_v1(data["secret"])).status_code == 200

    deleted = api_client.delete(f"/keys/{data['id']}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    denied = api_client.get("/api/v1/executions", headers=_v1(data["secret"]))
    assert denied.status_code == 401, denied.text


def test_rotate_key_invalidates_old_secret(api_client):
    _make_user("rotate-key@test.com")
    headers = _login(api_client, "rotate-key@test.com")
    original = _create_key_via_api(api_client, headers, "rotating")
    auth_old = _v1(original["secret"])

    rotated = api_client.post(f"/keys/{original['id']}/rotate", headers=headers)
    assert rotated.status_code == 200, rotated.text
    new_secret = rotated.json()["secret"]
    assert new_secret != original["secret"]
    assert rotated.json()["id"] == original["id"]
    assert rotated.json()["key_prefix"] == new_secret[:12]

    assert api_client.get("/api/v1/executions", headers=auth_old).status_code == 401
    assert api_client.get("/api/v1/executions", headers=_v1(new_secret)).status_code == 200
    listed = api_client.get("/keys", headers=headers).json()
    assert [item["key_prefix"] for item in listed] == [new_secret[:12]]
    assert all("secret" not in item and "key_hash" not in item for item in listed)


def test_scope_denied_returns_403(api_client):
    _make_user("scope-key@test.com")
    headers = _login(api_client, "scope-key@test.com")
    data = _create_key_via_api(api_client, headers, scopes=["read"])
    auth = _v1(data["secret"])

    assert api_client.get("/api/v1/executions", headers=auth).status_code == 200
    denied = api_client.post(
        "/api/v1/executions", json={"prompt": "hello"}, headers=auth
    )
    assert denied.status_code == 403, denied.text
    assert "execute" in denied.json()["detail"]


# ---------------------------------------------------------------------------
# v1 executions
# ---------------------------------------------------------------------------
def test_v1_create_and_get_execution_uses_key_org_only(api_client):
    org_id, user_id = _make_user("v1-create@test.com")
    headers = _login(api_client, "v1-create@test.com")
    key = _create_key_via_api(api_client, headers)
    auth = _v1(key["secret"])

    created = api_client.post(
        "/api/v1/executions",
        json={"prompt": "Write a short poem", "mode": "SINGLE", "budget": 0.25},
        headers=auth,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["organization_id"] == org_id
    assert body["user_id"] == user_id
    assert body["status"] in {"CREATED", "QUEUED"}

    fetched = api_client.get(f"/api/v1/executions/{body['id']}", headers=auth)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["prompt"] == "Write a short poem"
    assert fetched.json()["organization_id"] == org_id


def test_v1_list_executions_is_paginated(api_client):
    _make_user("v1-list@test.com")
    headers = _login(api_client, "v1-list@test.com")
    key = _create_key_via_api(api_client, headers)
    auth = _v1(key["secret"])
    for i in range(3):
        assert api_client.post(
            "/api/v1/executions", json={"prompt": f"task {i}"}, headers=auth
        ).status_code == 201

    page = api_client.get("/api/v1/executions?limit=2&offset=0", headers=auth)
    assert page.status_code == 200, page.text
    data = page.json()
    assert data["total"] == 3
    assert len(data["items"]) == 2
    assert data["limit"] == 2 and data["offset"] == 0


def test_v1_cancel_execution(api_client):
    _make_user("v1-cancel@test.com")
    headers = _login(api_client, "v1-cancel@test.com")
    key = _create_key_via_api(api_client, headers)
    auth = _v1(key["secret"])
    created = api_client.post(
        "/api/v1/executions", json={"prompt": "cancel me"}, headers=auth
    ).json()

    first = api_client.post(f"/api/v1/executions/{created['id']}/cancel", headers=auth)
    assert first.status_code == 200, first.text
    assert first.json() == {"id": created["id"], "status": "CANCELLED", "cancelled": True}
    second = api_client.post(f"/api/v1/executions/{created['id']}/cancel", headers=auth)
    assert second.json()["cancelled"] is False


def test_cross_org_isolation_with_two_keys(api_client):
    org_a, _ = _make_user("org-a-key@test.com")
    org_b, _ = _make_user("org-b-key@test.com")
    headers_a = _login(api_client, "org-a-key@test.com")
    headers_b = _login(api_client, "org-b-key@test.com")
    key_a = _create_key_via_api(api_client, headers_a, "a")["secret"]
    key_b = _create_key_via_api(api_client, headers_b, "b")["secret"]

    created = api_client.post(
        "/api/v1/executions", json={"prompt": "private"}, headers=_v1(key_a)
    ).json()
    assert created["organization_id"] == org_a

    assert api_client.get(
        f"/api/v1/executions/{created['id']}", headers=_v1(key_b)
    ).status_code == 404
    assert api_client.get(
        f"/api/v1/executions/{created['id']}/artifacts", headers=_v1(key_b)
    ).status_code == 404
    listed_b = api_client.get("/api/v1/executions", headers=_v1(key_b))
    assert listed_b.json()["total"] == 0
    assert org_b != org_a


def test_v1_artifact_list_and_download(api_client):
    _make_user("v1-artifact@test.com")
    headers = _login(api_client, "v1-artifact@test.com")
    key = _create_key_via_api(api_client, headers)["secret"]
    auth = _v1(key)
    execution = api_client.post(
        "/api/v1/executions", json={"prompt": "make artifact"}, headers=auth
    ).json()

    db = SessionLocal()
    try:
        db.add(
            Artifact(
                execution_id=execution["id"],
                name="report.txt",
                kind="text",
                content_type="text/plain",
                extra={"content": "hello external world"},
                size_bytes=20,
            )
        )
        db.commit()
        artifact_id = db.query(Artifact).order_by(Artifact.id.desc()).first().id
    finally:
        db.close()

    listed = api_client.get(f"/api/v1/executions/{execution['id']}/artifacts", headers=auth)
    assert listed.status_code == 200, listed.text
    assert any(item["id"] == artifact_id for item in listed.json())

    downloaded = api_client.get(f"/api/v1/artifacts/{artifact_id}/download", headers=auth)
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == b"hello external world"
    assert f"artifact-{artifact_id}" in downloaded.headers["content-disposition"]
    assert "report.txt" not in downloaded.headers["content-disposition"]


def test_v1_sse_events_format(api_client):
    _make_user("v1-sse@test.com")
    headers = _login(api_client, "v1-sse@test.com")
    key = _create_key_via_api(api_client, headers)["secret"]
    auth = _v1(key)
    execution = api_client.post(
        "/api/v1/executions", json={"prompt": "stream events"}, headers=auth
    ).json()

    streamed = api_client.get(
        f"/api/v1/executions/{execution['id']}/events"
        "?poll_interval_ms=50&max_idle=1",
        headers=auth,
    )
    assert streamed.status_code == 200, streamed.text
    assert "text/event-stream" in streamed.headers["content-type"]
    text = streamed.text
    assert "event: connected" in text
    assert "data: {\"execution_id\"" in text
    assert "event: done" in text


def test_v1_rate_limit_keyed_by_prefix(api_client, monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "RATE_LIMIT_PER_MIN", 2)
    _make_user("v1-ratelimit@test.com")
    headers = _login(api_client, "v1-ratelimit@test.com")
    key = _create_key_via_api(api_client, headers)["secret"]
    auth = _v1(key)
    responses = [api_client.get("/api/v1/executions", headers=auth) for _ in range(3)]
    assert [r.status_code for r in responses] == [200, 200, 429]
    assert "retry-after" in responses[-1].headers


def test_v1_never_exposes_admin_or_worker_endpoints(api_client):
    _make_user("v1-noadmin@test.com")
    headers = _login(api_client, "v1-noadmin@test.com")
    key = _create_key_via_api(api_client, headers)["secret"]
    auth = _v1(key)
    for path in ("/api/v1/worker/run-once", "/api/v1/admin/orgs", "/api/v1/providers"):
        assert api_client.post(path, headers=auth).status_code == 404


def test_keys_router_accepts_cookie_session(api_client, monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.settings, "COOKIE_AUTH_ENABLED", True)
    _make_user("cookie-keys@test.com")
    api_client.post(
        "/auth/login", json={"email": "cookie-keys@test.com", "password": "passw0rd"}
    )
    csrf = api_client.cookies.get("csrf_token")
    created = api_client.post(
        "/keys",
        json={"name": "cookie-key"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201, created.text
    assert created.json()["secret"].startswith("sk_live_")


# ---------------------------------------------------------------------------
# Request body size limit
# ---------------------------------------------------------------------------
def test_body_limit_rejects_oversized_json_with_413_and_allows_upload_path():
    app = FastAPI()
    setup_body_limit(app)

    @app.post("/json")
    def json_endpoint(payload: dict):
        return {"ok": True, "keys": list(payload)}

    @app.post("/artifacts")
    def upload_endpoint(request_data: dict):
        return {"ok": True}

    with TestClient(app) as client:
        small = client.post("/json", json={"ok": "small"})
        assert small.status_code == 200

        oversized = client.post("/json", json={"blob": "x" * (2 * 1024 * 1024 + 8)})
        assert oversized.status_code == 413, oversized.text
        assert oversized.json()["detail"] == "Request body too large"

        allowed_upload = client.post("/artifacts", json={"blob": "x" * (3 * 1024 * 1024)})
        assert allowed_upload.status_code == 200, allowed_upload.text

        oversized_upload = client.post("/artifacts", json={"blob": "x" * (12 * 1024 * 1024 + 8)})
        assert oversized_upload.status_code == 413
