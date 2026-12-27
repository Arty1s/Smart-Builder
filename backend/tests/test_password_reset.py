"""Password reset for logged-out people, with and without an email server."""

from __future__ import annotations

import pytest

from app.models import ContactMessage, User
from app.services import email as email_service

EMAIL = "locked@test.com"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("EMAIL_SMTP_HOST", raising=False)
    monkeypatch.delenv("DEV_EXPOSE_TOKENS", raising=False)
    monkeypatch.setenv("FRONTEND_URL", "https://skept.test")


@pytest.fixture
def account(client):
    assert client.post("/auth/register", json={"email": EMAIL, "password": "old-password"}).status_code == 201
    client.cookies.clear()


def _login(client, email, password):
    r = client.post("/auth/login", json={"email": email, "password": password})
    client.cookies.clear()
    return r


def _ask(client, email=EMAIL):
    return client.post("/auth/request-password-reset", json={"email": email})


def _token(text):
    return text.split("https://skept.test/reset-password#token=")[1].split()[0]


def _admin(client, db_session):
    client.post("/auth/register", json={"email": "boss@test.com", "password": "boss-password"})
    client.cookies.clear()
    db_session.query(User).filter_by(email="boss@test.com").update({"is_admin": True})
    db_session.commit()
    return {"Authorization": f"Bearer {_login(client, 'boss@test.com', 'boss-password').json()['access_token']}"}


def test_without_email_an_admin_passes_the_link_on(client, account, db_session):
    first, unknown = _ask(client), _ask(client, "nobody@test.com")
    assert first.json() == unknown.json()  # says nothing about who has an account
    assert first.json()["email_enabled"] is False
    _ask(client)  # asking twice doesn't fill the inbox
    rows = db_session.query(ContactMessage).all()
    assert [(r.email, r.topic) for r in rows] == [(EMAIL, "password_reset")]

    url = f"/admin/contact-messages/{rows[0].id}/reset-link"
    user = {"Authorization": f"Bearer {_login(client, EMAIL, 'old-password').json()['access_token']}"}
    assert client.post(url).status_code == 401
    assert client.post(url, headers=user).status_code == 403

    made = client.post(url, headers=_admin(client, db_session))
    assert made.status_code == 200, made.text
    assert made.json()["email"] == EMAIL
    body = {"token": _token(made.json()["link"]), "new_password": "new-password"}
    assert client.post("/auth/reset-password", json=body).status_code == 200
    assert client.post("/auth/reset-password", json=body).status_code == 400
    assert _login(client, EMAIL, "old-password").status_code == 401
    assert _login(client, EMAIL, "new-password").status_code == 200


def test_contact_form_cannot_pose_as_a_reset_request(client, account, db_session):
    msg = {"email": EMAIL, "message": "Please reset my password now", "topic": "password_reset"}
    assert client.post("/public/contact", json=msg).status_code == 422
    client.post("/public/contact", json={**msg, "topic": "account"})
    row = db_session.query(ContactMessage).one()
    r = client.post(f"/admin/contact-messages/{row.id}/reset-link", headers=_admin(client, db_session))
    assert r.status_code == 400


def test_with_email_the_link_is_sent(client, account, db_session, monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_HOST", "smtp.test")
    sent = []
    monkeypatch.setattr(email_service, "send", lambda **kw: sent.append(kw) or {"sent": True})
    r = _ask(client)
    assert r.json()["email_enabled"] is True and r.json()["dev_token"] is None
    assert sent[0]["to"] == EMAIL
    assert db_session.query(ContactMessage).count() == 0
    body = {"token": _token(sent[0]["body"]), "new_password": "new-password"}
    assert client.post("/auth/reset-password", json=body).status_code == 200


def test_failed_email_falls_back_to_the_admins(client, account, db_session, monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_HOST", "smtp.test")
    monkeypatch.setattr(email_service, "send", lambda **kw: {"sent": False})
    assert _ask(client).status_code == 200
    assert db_session.query(ContactMessage).one().topic == "password_reset"
