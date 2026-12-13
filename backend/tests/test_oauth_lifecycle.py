"""OAuth + email verification + password reset + session lifecycle (new suite)."""
from __future__ import annotations

import os
import re

import pytest
from fastapi.testclient import TestClient

from app.core.deps import get_db, reset_rate_limits
from app.db import SessionLocal
from app.services import api_keys as key_service
from app.services import oauth as oauth_service

pytestmark = pytest.mark.mock


@pytest.fixture(autouse=True)
def _clean_limiters():
    reset_rate_limits()
    yield
    reset_rate_limits()


@pytest.fixture
def client(monkeypatch):
    # Enable cookie auth for browser-style flows.
    monkeypatch.setenv("COOKIE_AUTH_ENABLED", "true")
    from app.main import app

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _register(client, email, password="initial-pass"):
    r = client.post("/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    return r.json()


def _login(client, email, password="initial-pass"):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _configure_oauth(monkeypatch):
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "google-client-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "google-client-secret")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_ID", "github-client-id")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_SECRET", "github-client-secret")


def _install_fake_http(monkeypatch, google_profile=None, github_user=None, github_emails=None, token="access-token"):
    google_profile = google_profile or {"sub": "g-123", "email": "guser@test.com", "name": "G User", "email_verified": True}

    def fake_post(url, data=None, headers=None, **kwargs):
        return 200, {"access_token": token}, ""

    def fake_get(url, headers=None, **kwargs):
        if "googleapis.com" in url or "userinfo" in url:
            return 200, google_profile, ""
        if url.endswith("/user/emails"):
            return 200, (github_emails or []), ""
        if "api.github.com/user" in url:
            return 200, (github_user or {}), ""
        return 200, {}, ""

    monkeypatch.setattr(oauth_service, "http_post", fake_post)
    monkeypatch.setattr(oauth_service, "http_get", fake_get)


class CaptureMailer:
    def __init__(self):
        self.calls = []

    def send(self, to, subject, body):
        self.calls.append({"to": to, "subject": subject, "body": body})
        return {"status": "not_sent", "sent": False}


def _inject_mailer(monkeypatch):
    mailer = CaptureMailer()
    monkeypatch.setattr("app.api.auth.mailer", mailer, raising=False)
    monkeypatch.setattr("app.api.auth.mailer_module", mailer, raising=False)
    return mailer


def _extract_token(body):
    m = re.search(r"token:\s*(\S+)", body)
    assert m, body
    return m.group(1).strip()


def _reset_request(client, email):
    client.cookies.clear()
    return client.post("/auth/password-reset/request", json={"email": email})


# 1
def test_oauth_login_unconfigured_503(client, monkeypatch):
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    r = client.get("/auth/oauth/google/login", follow_redirects=False)
    assert r.status_code == 503
    assert r.json()["detail"] == "oauth provider not configured"


# 2
def test_oauth_login_unknown_provider_404(client):
    r = client.get("/auth/oauth/unknown/login")
    assert r.status_code == 404


# 3
def test_oauth_login_redirect_contains_state_pkce_client_id(client, monkeypatch):
    _configure_oauth(monkeypatch)
    r = client.get("/auth/oauth/google/login", follow_redirects=False)
    assert r.status_code == 302
    loc = r.headers["location"]
    assert "client_id=google-client-id" in loc
    assert "code_challenge=" in loc
    assert "code_challenge_method=S256" in loc
    assert "state=" in loc


# 4
def test_oauth_callback_state_mismatch_rejected(client, monkeypatch):
    _configure_oauth(monkeypatch)
    r = client.get("/auth/oauth/google/login", follow_redirects=False)
    assert r.status_code == 302
    r2 = client.get("/auth/oauth/google/callback", follow_redirects=False, params={"code": "abc", "state": "wrong-state"})
    assert r2.status_code == 302
    assert "oauth_failed" in r2.headers["location"]


# 5
def test_oauth_google_happy_path_creates_user_and_me(client, monkeypatch):
    _configure_oauth(monkeypatch)
    _install_fake_http(monkeypatch)
    r = client.get("/auth/oauth/google/login", follow_redirects=False)
    assert r.status_code == 302
    state = client.cookies.get("oauth_state") or client.cookies.get("state")
    cb = client.get("/auth/oauth/google/callback", follow_redirects=False, params={"code": "authcode", "state": state})
    assert cb.status_code == 302
    assert cb.headers["location"].endswith("/chat")
    token = client.cookies.get("access_token")
    assert token
    me = client.get("/auth/me", headers=_bearer(token))
    assert me.status_code == 200, me.text
    assert me.json()["email"] == "guser@test.com"
    assert me.json()["is_verified"] is True


# 6
def test_oauth_repeat_login_reuses_user(client, monkeypatch):
    _configure_oauth(monkeypatch)
    _install_fake_http(monkeypatch)
    # first
    client.get("/auth/oauth/google/login", follow_redirects=False)
    state = client.cookies.get("oauth_state") or client.cookies.get("state")
    client.get("/auth/oauth/google/callback", follow_redirects=False, params={"code": "c1", "state": state})
    token1 = client.cookies.get("access_token")
    me1 = client.get("/auth/me", headers=_bearer(token1)).json()["id"]

    # second
    client.get("/auth/oauth/google/login", follow_redirects=False)
    state = client.cookies.get("oauth_state") or client.cookies.get("state")
    client.get("/auth/oauth/google/callback", follow_redirects=False, params={"code": "c2", "state": state})
    token2 = client.cookies.get("access_token")
    me2 = client.get("/auth/me", headers=_bearer(token2)).json()["id"]
    assert me1 == me2


# 7
def test_oauth_github_email_fallback(client, monkeypatch):
    _configure_oauth(monkeypatch)
    profile_user = {"id": 42, "login": "ghuser", "name": None, "email": None}
    emails = [{"email": "primary@github.com", "primary": True, "verified": True}]
    _install_fake_http(monkeypatch, github_user=profile_user, github_emails=emails)
    # override fake_get to handle github (already does)
    client.get("/auth/oauth/github/login", follow_redirects=False)
    state = client.cookies.get("oauth_state") or client.cookies.get("state")
    cb = client.get("/auth/oauth/github/callback", follow_redirects=False, params={"code": "ghcode", "state": state})
    assert cb.status_code == 302
    token = client.cookies.get("access_token")
    me = client.get("/auth/me", headers=_bearer(token))
    assert me.status_code == 200, me.text
    assert me.json()["email"] == "primary@github.com"
    assert me.json()["is_verified"] is True


# 8
def test_email_verification_confirm_and_reuse_rejected(client, monkeypatch):
    mailer = _inject_mailer(monkeypatch)
    _register(client, "ev@test.com")
    access = _login(client, "ev@test.com")
    # request verification
    r = client.post("/auth/email-verification/request", headers=_bearer(access))
    assert r.status_code == 200
    assert "token" not in r.json()
    assert len(mailer.calls) == 1
    raw = _extract_token(mailer.calls[0]["body"])
    # token string absent from response body
    assert raw not in r.text
    # confirm
    c = client.post("/auth/email-verification/confirm", json={"token": raw}, headers=_bearer(access))
    assert c.status_code == 200
    assert c.json().get("verified") is True
    # reuse
    reused = client.post("/auth/email-verification/confirm", json={"token": raw}, headers=_bearer(access))
    assert reused.status_code == 400
    me = client.get("/auth/me", headers=_bearer(access))
    assert me.json()["is_verified"] is True


# 9
def test_email_verification_token_not_in_response(client, monkeypatch):
    _inject_mailer(monkeypatch)
    _register(client, "ev2@test.com")
    access = _login(client, "ev2@test.com")
    r = client.post("/auth/email-verification/request", headers=_bearer(access))
    body = r.text
    # no token-like long string? at least ensure response json has no token key
    assert "verification_token" not in r.json()
    assert "token" not in r.json()


# 10
def test_password_reset_request_generic_unknown(client):
    known = _reset_request(client, "known@test.com")
    # create known user
    _register(client, "known@test.com")
    known = _reset_request(client, "known@test.com")
    unknown = _reset_request(client, "nobody@test.com")
    assert known.status_code == unknown.status_code == 200
    assert known.json()["message"] == unknown.json()["message"]
    assert "nobody@test.com" not in unknown.text


# 11
def test_password_reset_confirm_rotates_and_revokes(client, monkeypatch):
    mailer = _inject_mailer(monkeypatch)
    _register(client, "pr@test.com")
    _login(client, "pr@test.com")
    _login(client, "pr@test.com")
    access = _login(client, "pr@test.com")
    # request reset
    r = _reset_request(client, "pr@test.com")
    assert r.status_code == 200
    assert len(mailer.calls) >= 1
    raw = _extract_token(mailer.calls[-1]["body"])
    assert raw not in r.text
    # confirm
    c = client.post("/auth/password-reset/confirm", json={"token": raw, "new_password": "brand-new-pass"})
    assert c.status_code == 200, c.text
    # old password fails
    assert client.post("/auth/login", json={"email": "pr@test.com", "password": "initial-pass"}).status_code == 401
    # new works
    assert client.post("/auth/login", json={"email": "pr@test.com", "password": "brand-new-pass"}).status_code == 200
    # reuse rejected
    client.cookies.clear()
    reused = client.post("/auth/password-reset/confirm", json={"token": raw, "new_password": "another"})
    assert reused.status_code == 400


# 12
def test_password_reset_token_not_in_response(client, monkeypatch):
    mailer = _inject_mailer(monkeypatch)
    _register(client, "pr2@test.com")
    _reset_request(client, "pr2@test.com")
    r = _reset_request(client, "pr2@test.com")
    assert "token" not in r.json()


# 13
def test_sessions_list_and_revoke_own(client):
    _register(client, "sess@test.com")
    _login(client, "sess@test.com")
    _login(client, "sess@test.com")
    access = _login(client, "sess@test.com")
    listed = client.get("/auth/sessions", headers=_bearer(access))
    assert listed.status_code == 200
    sessions = listed.json()
    assert len(sessions) >= 3
    target = sessions[0]["id"]
    # need csrf for cookie? using bearer, no csrf required
    one = client.delete(f"/auth/sessions/{target}", headers=_bearer(access))
    assert one.status_code == 200
    remaining = client.get("/auth/sessions", headers=_bearer(access)).json()
    assert target not in {s["id"] for s in remaining}


# 14
def test_sessions_cross_user_404(client):
    _register(client, "owner@test.com")
    _register(client, "other@test.com")
    access_owner = _login(client, "owner@test.com")
    access_other = _login(client, "other@test.com")
    # other creates a session row
    other_sessions = client.get("/auth/sessions", headers=_bearer(access_other)).json()
    if other_sessions:
        fid = other_sessions[0]["id"]
        denied = client.delete(f"/auth/sessions/{fid}", headers=_bearer(access_owner))
        assert denied.status_code == 404


# 15
def test_mailer_unconfigured_records_not_sent(client, monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    from app.services import mailer as m
    res = m.send("a@b.com", "subj", "body with token abc")
    assert res.get("status") == "not_sent"


# 16
def test_oauth_token_absent_from_responses(client, monkeypatch):
    _configure_oauth(monkeypatch)
    _install_fake_http(monkeypatch)
    client.get("/auth/oauth/google/login", follow_redirects=False)
    state = client.cookies.get("oauth_state") or client.cookies.get("state")
    cb = client.get("/auth/oauth/google/callback", follow_redirects=False, params={"code": "secretcode", "state": state})
    # code should not appear
    assert "secretcode" not in cb.text
    assert "access-token" not in cb.text
