"""Website contact form and the platform admin inbox."""

from __future__ import annotations

import pytest

from app.models import ContactMessage
from app.services.rate_limit import reset_rate_limits

GOOD = {"name": "Ada", "email": "ada@example.com", "topic": "privacy", "message": "Please delete my account."}


@pytest.fixture(autouse=True)
def _fresh_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def test_message_reaches_the_admin_inbox(client, admin_token):
    client.cookies.clear()  # an anonymous visitor
    assert client.post("/public/contact", json=GOOD).status_code == 201
    body = client.get("/admin/contact-messages", headers=_h(admin_token)).json()
    assert body["new_count"] == 1
    msg = body["messages"][0]
    assert (msg["email"], msg["topic"], msg["status"]) == ("ada@example.com", "privacy", "new")

    r = client.patch(f"/admin/contact-messages/{msg['id']}", json={"status": "done"}, headers=_h(admin_token))
    assert r.json()["status"] == "done"
    assert client.get("/admin/contact-messages?status=new", headers=_h(admin_token)).json()["messages"] == []
    assert client.delete(f"/admin/contact-messages/{msg['id']}", headers=_h(admin_token)).status_code == 204
    assert client.delete(f"/admin/contact-messages/{msg['id']}", headers=_h(admin_token)).status_code == 404


def test_only_platform_admins_can_read(client, user_token, admin_token, monkeypatch):
    from app.core.config import settings

    assert client.get("/admin/contact-messages").status_code in (401, 403)
    assert client.get("/admin/contact-messages", headers=_h(user_token)).status_code == 403
    monkeypatch.setattr(settings, "PLATFORM_ADMIN_EMAILS", "someone-else@test.com")
    assert client.get("/admin/contact-messages", headers=_h(admin_token)).status_code == 403


@pytest.mark.parametrize(
    "bad", [{"email": "nope"}, {"message": "short"}, {"message": " " * 40}, {"topic": "other"}, {"message": "x" * 5001}]
)
def test_rejects_bad_input(client, bad):
    assert client.post("/public/contact", json={**GOOD, **bad}).status_code == 422


def test_honeypot_is_accepted_but_not_stored(client, db_session):
    assert client.post("/public/contact", json={**GOOD, "website": "http://spam"}).status_code == 201
    assert db_session.query(ContactMessage).count() == 0


def test_rate_limited_per_visitor(client):
    codes = [client.post("/public/contact", json=GOOD).status_code for _ in range(6)]
    assert codes == [201] * 5 + [429]
