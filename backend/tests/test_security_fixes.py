import os

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.csrf_middleware import setup_csrf


def H(token):
    return {"Authorization": f"Bearer {token}"}


def test_placeholder_secret_rejected(monkeypatch):
    monkeypatch.setenv("ALLOW_DEV_DEFAULTS", "false")
    monkeypatch.setenv("JWT_SECRET", "REPLACE_ME_32+_CHARS_MINIMUM")
    monkeypatch.setenv("CREDENTIALS_KEY", "not-a-fernet-key")
    from app.core.config import Settings

    with pytest.raises(ValueError):
        Settings(_env_file=None)


def _csrf_app():
    app = FastAPI()

    @app.post("/mutate")
    def mutate():
        return {"ok": True}

    setup_csrf(app)
    return app


def test_csrf_middleware_blocks_cookie_post_without_header():
    app = _csrf_app()
    with TestClient(app) as c:
        c.cookies.set("access_token", "dummy")
        c.cookies.set("csrf_token", "abc")
        r = c.post("/mutate")
        assert r.status_code == 403


def test_csrf_middleware_allows_bearer():
    app = _csrf_app()
    with TestClient(app) as c:
        r = c.post("/mutate", headers={"Authorization": "Bearer dummy"})
        assert r.status_code == 200


def test_access_token_ttl_default():
    from app.core.config import settings

    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 60


def test_private_base_url_rejected(client, admin_token):
    r = client.post(
        "/providers",
        json={"name": "priv", "base_url": "http://127.0.0.1:8000"},
        headers=H(admin_token),
    )
    assert r.status_code == 400


def test_oversized_project_name_rejected(client, user_token):
    r = client.post("/projects", json={"name": "a" * 10000}, headers=H(user_token))
    assert r.status_code == 422


def test_oversized_prompt_rejected(client, user_token):
    r = client.post("/executions", json={"prompt": "a" * 30000}, headers=H(user_token))
    assert r.status_code == 422


def test_register_generic_message(client):
    r1 = client.post("/auth/register", json={"email": "dup@test.com", "password": "password123"})
    assert r1.status_code in (200, 201)
    client.cookies.clear()
    r2 = client.post("/auth/register", json={"email": "dup@test.com", "password": "password123"})
    assert r2.status_code == 400
    assert r2.json()["detail"] == "Registration unavailable for this email"


def test_audit_row_written_on_provider_create(client, admin_token, db_session):
    from app.models import AuditLog

    r = client.post("/providers", json={"name": "auditprov"}, headers=H(admin_token))
    assert r.status_code == 201
    db_session.expire_all()
    row = db_session.query(AuditLog).filter(AuditLog.action == "provider.create").first()
    assert row is not None


def test_artifact_filename_sanitized(client, user_token, db_session):
    from app.models import Artifact, User

    # Owner-less artifacts are intentionally not downloadable (tenant gate
    # fails closed), so give this one an explicit owning organization.
    owner = db_session.query(User).filter(User.email == "user@test.com").first()
    art = Artifact(
        name='evil"; rm -rf',
        content_type="text/plain",
        extra={"content": "hi", "organization_id": owner.organization_id},
    )
    db_session.add(art)
    db_session.commit()
    db_session.refresh(art)

    r = client.get(f"/artifacts/{art.id}/download", headers=H(user_token))
    assert r.status_code == 200
    cd = r.headers.get("content-disposition", "")
    assert "evil" not in cd
    assert f"artifact-{art.id}" in cd


def test_seed_guard(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("SEED_ALLOW_PROD", raising=False)
    import seed

    with pytest.raises(RuntimeError) as exc:
        seed.seed_demo()
    assert "SEED_ALLOW_PROD" in str(exc.value)