"""P0 auth/security hardening tests (HY4-Sec).

Covers: production fail-fast config, opaque hashed refresh tokens, single-use
rotation, reuse detection/family revocation, cookie transport, CSRF, login
throttling, ownership helpers and secret redaction.
"""
from __future__ import annotations

import logging

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app.core import refresh_store
from app.core.config import Settings
from app.core.deps import assert_org_access, get_user_orgs, reset_rate_limits
from app.core.logging_config import redact_text
from app.core.security import hash_refresh_token

pytestmark = pytest.mark.mock


@pytest.fixture(autouse=True)
def _clean_limiters():
    reset_rate_limits()
    yield
    reset_rate_limits()


def _register_and_login(client, email="hardening@test.com", password="hardening-pass-123"):
    reg = client.post("/auth/register", json={"email": email, "password": password})
    assert reg.status_code == 201, reg.text
    login = client.post("/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return reg, login


def test_production_config_rejects_placeholders_and_wildcard_cors(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "change-me-in-production")
    monkeypatch.setenv("CREDENTIALS_KEY", "generate-a-fernet-key")
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(ValidationError) as exc:
        Settings()
    message = str(exc.value)
    assert "JWT_SECRET" in message
    assert "CREDENTIALS_KEY" in message
    assert "CORS_ORIGINS" in message


def test_production_config_rejects_short_secret_but_accepts_strong_values(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("CREDENTIALS_KEY", key)
    monkeypatch.setenv("JWT_SECRET", "short-secret")
    with pytest.raises(ValidationError):
        Settings()

    monkeypatch.setenv("JWT_SECRET", "a" * 48)
    settings = Settings()
    assert settings.is_production
    assert settings.cors_origins_list == ["https://app.example.com"]
    assert settings.cookie_secure is True
    assert settings.cookie_auth_enabled is True


def test_login_sets_httponly_samesite_secure_cookie_and_keeps_bearer_body(client, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.COOKIE_SECURE", True)
    _register_and_login(client)
    login = client.post(
        "/auth/login", json={"email": "hardening@test.com", "password": "hardening-pass-123"}
    )
    cookies = login.headers.get_list("set-cookie")
    access_cookies = [c for c in cookies if c.startswith("access_token=")]
    assert access_cookies, cookies
    assert "HttpOnly" in access_cookies[0]
    assert "Secure" in access_cookies[0]
    assert "SameSite=lax" in access_cookies[0].lower().replace("samesite=", "SameSite=")
    body = login.json()
    assert body["token_type"] == "bearer"
    assert "refresh_token" not in body
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200


def test_cookie_auth_works_when_opted_in(client, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.COOKIE_AUTH_ENABLED", True)
    _register_and_login(client)
    me = client.get("/auth/me")  # no Authorization header, cookie only
    assert me.status_code == 200, me.text
    assert me.json()["email"] == "hardening@test.com"


def test_refresh_rotation_is_single_use(client):
    _register_and_login(client)
    old_refresh = client.cookies.get("refresh_token")
    assert old_refresh
    csrf = client.cookies.get("csrf_token")

    rotated = client.post("/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["access_token"]
    new_refresh = client.cookies.get("refresh_token")
    assert new_refresh != old_refresh

    # The newly issued token can itself be rotated once.
    second = client.post("/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert second.status_code == 200, second.text
    assert client.cookies.get("refresh_token") != new_refresh


def test_refresh_reuse_revokes_whole_family(client):
    _register_and_login(client)
    original = client.cookies.get("refresh_token")
    csrf = client.cookies.get("csrf_token")
    first = client.post("/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert first.status_code == 200
    rotated = client.cookies.get("refresh_token")

    # Replaying the consumed token must revoke the rotated descendant too.
    client.cookies.clear()
    client.cookies.set("refresh_token", original)
    client.cookies.set("csrf_token", csrf)
    replay = client.post("/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert replay.status_code == 401, replay.text

    client.cookies.clear()
    client.cookies.set("refresh_token", rotated)
    client.cookies.set("csrf_token", csrf)
    after_revoke = client.post("/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert after_revoke.status_code == 401, after_revoke.text


def test_refresh_token_is_hashed_at_rest(client, db_session):
    _register_and_login(client)
    raw = client.cookies.get("refresh_token")
    rows = db_session.execute(select(refresh_store.refresh_tokens)).mappings().all()
    assert rows
    # Register and login each issue a token; the cookie holds the latest one.
    assert hash_refresh_token(raw) in {row["token_hash"] for row in rows}
    assert all(row["token_hash"] != raw for row in rows)
    assert all(raw not in str(dict(row)) for row in rows)


def test_csrf_blocks_cookie_mutations_without_matching_header(client):
    _register_and_login(client)
    csrf = client.cookies.get("csrf_token")
    assert csrf
    missing = client.post("/auth/refresh")
    assert missing.status_code == 403, missing.text
    wrong = client.post("/auth/refresh", headers={"X-CSRF-Token": "not-the-cookie"})
    assert wrong.status_code == 403
    allowed = client.post("/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert allowed.status_code == 200, allowed.text


def test_login_throttle_returns_429_with_retry_after(client, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.LOGIN_RATE_LIMIT_PER_MIN", 2)
    client.post("/auth/register", json={"email": "throttle@test.com", "password": "correct-pass"})
    bad = {"email": "throttle@test.com", "password": "wrong-pass"}
    assert client.post("/auth/login", json=bad).status_code == 401
    assert client.post("/auth/login", json=bad).status_code == 401
    limited = client.post("/auth/login", json=bad)
    assert limited.status_code == 429, limited.text
    assert int(limited.headers["retry-after"]) >= 1

    # A success clears the failed-attempt counter.
    ok = client.post("/auth/login", json={"email": "throttle@test.com", "password": "correct-pass"})
    assert ok.status_code == 200
    assert client.post("/auth/login", json=bad).status_code == 401


def test_general_rate_limit_is_per_user_and_path(client, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.RATE_LIMIT_PER_MIN", 2)
    _register_and_login(client)
    token = client.cookies.get("access_token")
    assert token
    headers = {"Authorization": f"Bearer {token}"}
    for _ in range(2):
        assert client.get("/auth/me", headers=headers).status_code == 200
    limited = client.get("/auth/me", headers=headers)
    assert limited.status_code == 429
    assert "retry-after" in limited.headers
    # Different path has its own bucket.
    assert client.get("/projects", headers=headers).status_code == 200


def test_ownership_helpers_deny_cross_tenant_access(db_session):
    from app.core.security import hash_password
    from app.models import Organization, OrganizationMember, User

    org_a = Organization(name="Org A", slug="sec-org-a", is_active=True)
    org_b = Organization(name="Org B", slug="sec-org-b", is_active=True)
    db_session.add_all([org_a, org_b])
    db_session.flush()
    user_a = User(
        email="sec-a@test.com", hashed_password=hash_password("pass"),
        is_active=True, organization_id=org_a.id,
    )
    db_session.add(user_a)
    db_session.flush()
    db_session.add(OrganizationMember(organization_id=org_a.id, user_id=user_a.id, role="member"))
    db_session.commit()

    assert org_a.id in get_user_orgs(db_session, user_a)
    assert assert_org_access(db_session, user_a, org_a.id) == org_a.id
    with pytest.raises(HTTPException) as exc:
        assert_org_access(db_session, user_a, org_b.id)
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException):
        assert_org_access(db_session, user_a, None)


def test_logout_revokes_all_refresh_sessions(client, db_session):
    _register_and_login(client)
    csrf = client.cookies.get("csrf_token")
    response = client.post("/auth/logout", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200, response.text
    assert response.json()["revoked_sessions"] >= 1
    assert client.cookies.get("access_token") is None
    assert client.cookies.get("refresh_token") is None
    rows = db_session.execute(select(refresh_store.refresh_tokens)).mappings().all()
    assert rows and all(row["revoked_at"] is not None for row in rows)


def test_audit_hooks_record_auth_events(client, db_session):
    pytest.importorskip("app.services.audit")
    from app.models import AuditLog

    _register_and_login(client)
    actions = {row.action for row in db_session.query(AuditLog).all()}
    assert "auth.register" in actions
    assert "auth.login" in actions


def test_secrets_are_not_logged(client, caplog):
    secret_password = "never-log-this-password-918273"
    caplog.set_level(logging.INFO)
    reg = client.post("/auth/register", json={"email": "nolog@test.com", "password": secret_password})
    assert reg.status_code == 201
    login = client.post("/auth/login", json={"email": "nolog@test.com", "password": secret_password})
    assert login.status_code == 200
    assert secret_password not in caplog.text
    assert login.json()["access_token"] not in caplog.text
    assert "Set-Cookie" not in caplog.text
    masked = redact_text("Authorization: Bearer abc.def.ghi Set-Cookie: refresh_token=secret-value")
    assert "abc.def.ghi" not in masked
    assert "secret-value" not in masked
