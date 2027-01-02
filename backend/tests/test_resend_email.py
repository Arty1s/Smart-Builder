"""Resend HTTP email transport: registration verification, resend, reset."""

from __future__ import annotations

import re
import pytest

from app.services import email as email_service
from app.services import mailer as mailer_service


class FakeResponse:
    def __init__(self, status_code: int, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def _resend_env(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key_123")
    monkeypatch.setenv("RESEND_FROM", "Skept <no-reply@skept.test>")
    monkeypatch.setenv("FRONTEND_URL", "https://skept.test")
    monkeypatch.delenv("EMAIL_SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)


def _capture_post(monkeypatch, response):
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return response

    monkeypatch.setattr(email_service.httpx, "post", fake_post)
    return calls


def test_resend_configured_and_send_payload(monkeypatch):
    calls = _capture_post(monkeypatch, FakeResponse(200, {"id": "msg_123"}))
    assert email_service.configured() is True
    assert email_service.resend_configured() is True
    result = email_service.send("user@test.com", "Hello", "Plain body", html="<p>Hi</p>")
    assert result["sent"] is True
    assert result["provider"] == "resend"
    assert result["id"] == "msg_123"
    assert calls[0]["url"] == "https://api.resend.com/emails"
    assert calls[0]["headers"]["Authorization"] == "Bearer re_test_key_123"
    assert calls[0]["json"]["from"] == "Skept <no-reply@skept.test>"
    assert calls[0]["json"]["to"] == ["user@test.com"]
    assert calls[0]["json"]["subject"] == "Hello"
    assert calls[0]["json"]["text"] == "Plain body"
    assert calls[0]["json"]["html"] == "<p>Hi</p>"


def test_resend_http_error_honest_and_no_secret_leak(monkeypatch):
    _capture_post(monkeypatch, FakeResponse(403, {"message": "domain not verified"}))
    result = email_service.send("user@test.com", "Hello", "Body")
    assert result["sent"] is False
    assert result["reason"] == "email send failed"
    assert "re_test_key_123" not in str(result)


def test_resend_network_error_honest(monkeypatch):
    def boom(*a, **k):
        raise OSError("network down")

    monkeypatch.setattr(email_service.httpx, "post", boom)
    result = email_service.send("user@test.com", "Hello", "Body")
    assert result["sent"] is False
    assert "re_test_key_123" not in str(result)


def test_mailer_uses_resend_and_keeps_status_shape(monkeypatch):
    _capture_post(monkeypatch, FakeResponse(200, {"id": "msg_9"}))
    result = mailer_service.send("u@test.com", "Verify", "Your verification token: abc")
    assert result["status"] == "sent"
    assert result["sent"] is True
    assert result["provider"] == "resend"


def test_unconfigured_is_honest_without_resend_key(monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    # settings may hold a real value from .env; force the unconfigured path.
    monkeypatch.setattr(email_service, "settings", type("S", (), {
        "ALLOW_DEV_DEFAULTS": False, "RESEND_API_KEY": "", "EMAIL_SMTP_HOST": "",
        "SMTP_HOST": "", "EMAIL_SMTP_PORT": "", "EMAIL_SMTP_USER": "", "EMAIL_SMTP_PASS": "",
        "EMAIL_SMTP_FROM": "", "EMAIL_SMTP_STARTTLS": "", "SMTP_PORT": "", "SMTP_USERNAME": "",
        "SMTP_PASSWORD": "", "SMTP_FROM": "", "SMTP_STARTTLS": "", "EMAIL_FROM": "",
        "RESEND_FROM": "", "RESEND_REPLY_TO": "", "EMAIL_REPLY_TO": "", "RESEND_API_URL": "",
        "EMAIL_DEV_TOKENS_ENABLED": "", "EMAIL_DEV_TOKENS_IN_RESPONSE": "",
    })())
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert email_service.configured() is False
    res = email_service.send("a@b.com", "s", "b")
    assert res == {"sent": False, "reason": "email transport not configured"}


def test_smtp_still_used_without_resend_key(monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setattr(email_service, "settings", type("S", (), {
        "ALLOW_DEV_DEFAULTS": False, "RESEND_API_KEY": "", "EMAIL_SMTP_HOST": "smtp.test",
        "SMTP_HOST": "", "EMAIL_SMTP_PORT": "587", "EMAIL_SMTP_USER": "", "EMAIL_SMTP_PASS": "",
        "EMAIL_SMTP_FROM": "", "EMAIL_SMTP_STARTTLS": "", "SMTP_PORT": "", "SMTP_USERNAME": "",
        "SMTP_PASSWORD": "", "SMTP_FROM": "", "SMTP_STARTTLS": "", "EMAIL_FROM": "",
        "RESEND_FROM": "", "RESEND_REPLY_TO": "", "EMAIL_REPLY_TO": "", "RESEND_API_URL": "",
        "EMAIL_DEV_TOKENS_ENABLED": "", "EMAIL_DEV_TOKENS_IN_RESPONSE": "",
    })())
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["host"] = host

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, u, p):
            pass

        def send_message(self, msg):
            sent["subject"] = msg["Subject"]

    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)
    res = email_service.send("a@b.com", "Subj", "Body")
    assert res["sent"] is True and res["provider"] == "smtp"
    assert sent == {"host": "smtp.test", "subject": "Subj"}


def test_resend_falls_back_to_smtp_on_failure(monkeypatch):
    _capture_post(monkeypatch, FakeResponse(500))
    monkeypatch.setenv("EMAIL_SMTP_HOST", "smtp.test")
    used = []

    class FakeSMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, u, p):
            pass

        def send_message(self, msg):
            used.append(msg["Subject"])

    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)
    res = email_service.send("a@b.com", "Fallback", "Body")
    assert res["sent"] is True and res["provider"] == "smtp"
    assert used == ["Fallback"]


def test_header_injection_cleaned(monkeypatch):
    calls = _capture_post(monkeypatch, FakeResponse(200, {"id": "m"}))
    email_service.send("user@test.com", "Hello\r\nBcc: evil@test.com", "Body")
    assert "\r" not in calls[0]["json"]["subject"]
    assert "\n" not in calls[0]["json"]["subject"]
    assert "Bcc:" in calls[0]["json"]["subject"]  # folded into subject, not a header


def test_register_sends_verification_email_via_resend(client, monkeypatch):
    calls = _capture_post(monkeypatch, FakeResponse(200, {"id": "msg_reg"}))
    r = client.post("/auth/register", json={"email": "new@test.com", "password": "secret123"})
    assert r.status_code == 201, r.text
    assert len(calls) == 1
    payload = calls[0]["json"]
    assert payload["to"] == ["new@test.com"]
    assert "verify" in payload["subject"].lower()
    assert "https://skept.test/verify-email#token=" in payload["text"]
    assert not re.search(r"re_test_key_123", r.text)


def test_resend_verification_endpoint_uses_resend(client, monkeypatch):
    _capture_post(monkeypatch, FakeResponse(200, {"id": "msg_v"}))
    client.post("/auth/register", json={"email": "resend@test.com", "password": "secret123"})
    token_resp = client.post("/auth/login", json={"email": "resend@test.com", "password": "secret123"})
    assert token_resp.status_code == 200, token_resp.text
    bearer = {"Authorization": f"Bearer {token_resp.json()['access_token']}"}
    # second request hits the resend endpoint and must not leak the token
    calls = _capture_post(monkeypatch, FakeResponse(200, {"id": "msg_v2"}))
    r = client.post("/auth/email-verification/request", headers=bearer)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["sent"] is True
    assert body["email_enabled"] is True
    assert "token" not in body
    assert len(calls) == 1
    text = calls[0]["json"]["text"]
    token = re.search(r"token:\s*(\S+)", text).group(1)
    assert "https://skept.test/verify-email#token=" + token in text
    confirm = client.post("/auth/email-verification/confirm", json={"token": token}, headers=bearer)
    assert confirm.status_code == 200, confirm.text


def test_register_send_failure_does_not_fail_registration(client, monkeypatch):
    _capture_post(monkeypatch, FakeResponse(500))
    r = client.post("/auth/register", json={"email": "still@test.com", "password": "secret123"})
    assert r.status_code == 201, r.text
    login = client.post("/auth/login", json={"email": "still@test.com", "password": "secret123"})
    assert login.status_code == 200, login.text
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "still@test.com"
