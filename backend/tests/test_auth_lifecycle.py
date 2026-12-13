"""Email verification, password reset and session lifecycle (SEC-011/SEC-013)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.auth import router as auth_router
from app.core import refresh_store
from app.core.deps import get_db, reset_rate_limits
from app.db import SessionLocal
from app.services import api_keys as key_service

pytestmark = pytest.mark.mock


@pytest.fixture(autouse=True)
def _clean_limiters(monkeypatch):
    # V4-012: dev_token exposure now requires the explicit opt-in flag.
    monkeypatch.setenv("DEV_EXPOSE_TOKENS", "true")
    reset_rate_limits()
    yield
    reset_rate_limits()


@pytest.fixture
def auth_client():
    app = FastAPI()
    app.include_router(auth_router)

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


def _register(client, email="lifecycle@test.com", password="initial-pass"):
    response = client.post(
        "/auth/register", json={"email": email, "password": password}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _login(client, email="lifecycle@test.com", password="initial-pass"):
    response = client.post(
        "/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _csrf(client) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("csrf_token")}


def test_registration_defaults_to_unverified_and_issues_dev_token(auth_client):
    user = _register(auth_client, "unverified@test.com")
    assert user["is_verified"] is False
    assert user["verification_token"]
    # Verification is non-blocking: login works immediately.
    headers = _login(auth_client, "unverified@test.com")
    me = auth_client.get("/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["is_verified"] is False


def test_verify_email_single_use_and_me_is_verified(auth_client):
    user = _register(auth_client, "verify@test.com")
    token = user["verification_token"]
    first = auth_client.post("/auth/verify-email", json={"token": token})
    assert first.status_code == 200, first.text
    assert first.json() == {"status": "ok", "verified": True}

    reused = auth_client.post("/auth/verify-email", json={"token": token})
    assert reused.status_code == 400, reused.text

    headers = _login(auth_client, "verify@test.com")
    assert auth_client.get("/auth/me", headers=headers).json()["is_verified"] is True


def test_verify_email_rejects_invalid_token(auth_client):
    _register(auth_client, "bad-verify@test.com")
    bad = auth_client.post("/auth/verify-email", json={"token": "not-a-token"})
    assert bad.status_code == 400
    assert bad.json()["detail"] == "Invalid or expired verification token"


def test_request_password_reset_is_generic_for_unknown_email(auth_client):
    known = auth_client.post(
        "/auth/request-password-reset", json={"email": "known@test.com"}
    )
    unknown = auth_client.post(
        "/auth/request-password-reset", json={"email": "nobody@test.com"}
    )
    assert known.status_code == unknown.status_code == 200
    assert known.json()["message"] == unknown.json()["message"]
    assert "If the account exists" in known.json()["message"]
    assert unknown.json()["dev_token"] is None
    assert "nobody@test.com" not in unknown.text


def test_reset_password_single_use_and_revokes_refresh_and_sessions(auth_client):
    _register(auth_client, "reset@test.com")
    _login(auth_client, "reset@test.com")
    _login(auth_client, "reset@test.com")

    db = SessionLocal()
    try:
        before_refresh = db.execute(select(refresh_store.refresh_tokens)).mappings().all()
        before_sessions = db.execute(select(key_service.user_sessions)).mappings().all()
    finally:
        db.close()
    assert len(before_refresh) >= 3  # register + two logins
    assert len(before_sessions) >= 3

    requested = auth_client.post(
        "/auth/request-password-reset", json={"email": "reset@test.com"}
    )
    assert requested.status_code == 200
    token = requested.json()["dev_token"]
    assert token

    reset = auth_client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": "brand-new-pass"},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["revoked_refresh"] >= 1
    assert reset.json()["revoked_sessions"] >= 1

    db = SessionLocal()
    try:
        after_refresh = db.execute(select(refresh_store.refresh_tokens)).mappings().all()
        after_sessions = db.execute(select(key_service.user_sessions)).mappings().all()
    finally:
        db.close()
    assert after_refresh and all(row["revoked_at"] is not None for row in after_refresh)
    assert after_sessions and all(row["revoked_at"] is not None for row in after_sessions)

    reused = auth_client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": "another-pass"},
    )
    assert reused.status_code == 400

    assert (
        auth_client.post(
            "/auth/login",
            json={"email": "reset@test.com", "password": "initial-pass"},
        ).status_code
        == 401
    )
    assert (
        auth_client.post(
            "/auth/login",
            json={"email": "reset@test.com", "password": "brand-new-pass"},
        ).status_code
        == 200
    )


def test_expired_reset_token_is_rejected(auth_client):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import update

    _register(auth_client, "expired@test.com")
    token = auth_client.post(
        "/auth/request-password-reset", json={"email": "expired@test.com"}
    ).json()["dev_token"]
    assert token

    db = SessionLocal()
    try:
        db.execute(
            update(key_service.auth_tokens)
            .where(key_service.auth_tokens.c.kind == "reset_password")
            .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
        )
        db.commit()
    finally:
        db.close()

    response = auth_client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": "never-applied"},
    )
    assert response.status_code == 400
    assert (
        auth_client.post(
            "/auth/login",
            json={"email": "expired@test.com", "password": "initial-pass"},
        ).status_code
        == 200
    )


def test_sessions_list_revoke_one_and_revoke_all(auth_client):
    _register(auth_client, "sessions@test.com")
    _login(auth_client, "sessions@test.com")
    _login(auth_client, "sessions@test.com")
    headers = _login(auth_client, "sessions@test.com")

    listed = auth_client.get("/auth/sessions", headers=headers)
    assert listed.status_code == 200, listed.text
    sessions = listed.json()
    assert len(sessions) >= 3
    assert all("session_id" in item for item in sessions)

    target = sessions[0]["id"]
    one = auth_client.delete(f"/auth/sessions/{target}", headers={**headers, **_csrf(auth_client)})
    assert one.status_code == 200, one.text
    remaining = auth_client.get("/auth/sessions", headers=headers).json()
    assert len(remaining) == len(sessions) - 1
    assert target not in {item["id"] for item in remaining}

    # Other users' session rows are not revocable.
    other = auth_client.post(
        "/auth/register", json={"email": "other-session@test.com", "password": "initial-pass"}
    )
    assert other.status_code == 201
    foreign = auth_client.get("/auth/sessions", headers=_login(auth_client, "other-session@test.com")).json()
    if foreign:
        denied = auth_client.delete(
            f"/auth/sessions/{foreign[0]['id']}",
            headers={**headers, **_csrf(auth_client)},
        )
        assert denied.status_code == 404

    all_revoked = auth_client.post(
        "/auth/sessions/revoke-all", headers={**headers, **_csrf(auth_client)}
    )
    assert all_revoked.status_code == 200, all_revoked.text
    assert auth_client.get("/auth/sessions", headers=headers).json() == []


def test_logout_revokes_tracked_sessions(auth_client):
    _register(auth_client, "logout@test.com")
    _login(auth_client, "logout@test.com")
    headers = _login(auth_client, "logout@test.com")

    response = auth_client.post(
        "/auth/logout", headers={**headers, **_csrf(auth_client)}
    )
    assert response.status_code == 200, response.text
    assert response.json()["revoked_sessions"] >= 1
    assert auth_client.cookies.get("access_token") is None

    db = SessionLocal()
    try:
        rows = db.execute(select(key_service.user_sessions)).mappings().all()
    finally:
        db.close()
    assert rows and all(row["revoked_at"] is not None for row in rows)
