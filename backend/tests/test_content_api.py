"""Blog, patch notes and newsletter: what visitors can see, and who gets an email."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models import Newsletter, NewsletterSend, NewsletterSubscriber, ShippedUpdate
from app.services import email
from app.social import newsletter, store, updates

pytestmark = pytest.mark.mock

API = "/admin/content"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setenv("FRONTEND_URL", "https://skept.test")
    monkeypatch.delenv("EMAIL_SMTP_HOST", raising=False)


@pytest.fixture(autouse=True)
def _no_limits(monkeypatch):
    monkeypatch.setattr("app.api.content.check_rate_limit", lambda *a, **k: None)


@pytest.fixture
def admin(client, admin_token):
    client.cookies.clear()  # what is left is a visitor; admin calls carry the token

    def call(method, path, **kw):
        prefix = "" if path.startswith("/admin") else API
        return client.request(method, prefix + path, headers={"Authorization": f"Bearer {admin_token}"}, **kw)

    return call


@pytest.fixture
def outbox(monkeypatch):
    sent, broken = [], set()

    def send(to, subject, body, *, html=None, headers=None):
        if to in broken:
            return {"sent": False}
        sent.append({"to": to, "subject": subject, "text": body, "html": html, "headers": headers or {}})
        return {"sent": True}

    monkeypatch.setattr(email, "configured", lambda: True)
    monkeypatch.setattr(email, "send", send)
    return SimpleNamespace(sent=sent, broken=broken)


def _soon(hours=1):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def test_admin_only(client, user_token):
    for method, path in [("GET", "/articles"), ("POST", "/articles"), ("GET", "/updates"), ("POST", "/updates/sync"),
                         ("GET", "/newsletters"), ("POST", "/newsletters/1/send"), ("GET", "/subscribers")]:
        assert client.request(method, API + path, headers={"Authorization": f"Bearer {user_token}"}).status_code == 403, path
        assert client.request(method, API + path).status_code in (401, 403), path


def test_only_live_articles_are_public(client, admin):
    media = admin("POST", "/admin/social/media?name=a.png", content=PNG).json()["id"]
    draft = {"title": "Héllo, World!", "summary": "S", "body": f"Hi ![x](media:{media})"}
    a = admin("POST", "/articles", json=draft).json()
    assert a["slug"] == "hello-world" and a["status"] == "draft"
    hidden = [f"/public/blog/{a['slug']}", f"/public/media/{media}"]
    assert client.get("/public/blog").json() == [] and [client.get(p).status_code for p in hidden] == [404, 404]

    url = f"/articles/{a['id']}"
    admin("PUT", url, json={**draft, "action": "publish", "publish_at": _soon()})
    assert client.get("/public/blog").json() == [] and [client.get(p).status_code for p in hidden] == [404, 404]

    live = admin("PUT", url, json={**draft, "action": "publish", "publish_at": _soon(-1)}).json()
    assert client.get(hidden[0]).json()["body"] == draft["body"] and client.get(hidden[1]).content == PNG
    # Fixing a typo later keeps the address and the date.
    fixed = admin("PUT", url, json={**draft, "title": "Hello again", "action": "publish"}).json()
    assert (fixed["slug"], fixed["published_at"]) == (live["slug"], live["published_at"])
    assert admin("POST", "/articles", json={"title": "Hello world"}).json()["slug"] == "hello-world-2"

    assert admin("DELETE", url).status_code == 204
    assert client.get("/public/blog").json() == [] and not store.media_path(media).exists()
    assert client.get("/public/media/..%2fapp.db").status_code == 404


def test_patch_notes_become_drafts_only(client, admin, db_session, monkeypatch):
    merged = [
        {"number": 7, "title": "Add a blog", "merged_at": "2026-12-27T10:00:00Z",
         "body": "<!-- x -->\n_Requested by **A** · [t](u)_\n\nA blog.\n\n🤖 Generated with [Claude Code](c)\n\nhttps://claude.ai/code/session_1"},
        {"number": 8, "title": "Fix login", "merged_at": "2026-12-28T10:00:00Z", "body": None},
    ]
    monkeypatch.setattr(updates, "fetch_merged", lambda: merged)
    assert admin("POST", "/updates/sync").json() == {"new": 2}
    assert admin("POST", "/updates/sync").json() == {"new": 0}
    rows = admin("GET", "/updates").json()
    assert [(u["number"], u["details"], u["used"]) for u in rows] == [(8, "", False), (7, "A blog.", False)]

    admin("POST", "/admin/social/accounts", json={"platform": "x", "name": "X"})
    made = admin("POST", "/updates/draft", json={"numbers": [7, 8], "title": "What's new", "channels": ["newsletter", "social"]}).json()
    assert set(made) == {"article", "newsletter", "social"}
    [article] = admin("GET", "/articles").json()
    assert (article["kind"], article["status"], article["body"]) == ("update", "draft", "- Fix login\n- Add a blog")
    [issue] = admin("GET", "/newsletters").json()["newsletters"]
    assert issue["status"] == "draft" and "https://skept.test/blog/what-s-new" in issue["body"]
    [post] = admin("GET", "/admin/social/posts").json()
    assert post["status"] == "draft" and len(post["deliveries"]) == 1 and post["body"].endswith("/blog/what-s-new")
    assert client.get("/public/blog").json() == []
    assert all(u["used"] for u in admin("GET", "/updates").json())
    monkeypatch.setattr(updates, "fetch_merged", lambda: (_ for _ in ()).throw(updates.SyncError("down")))
    assert admin("POST", "/updates/sync").status_code == 502
    assert db_session.query(ShippedUpdate).count() == 2


def test_signup_without_email_waits_for_confirmation(client, admin, db_session, outbox, monkeypatch):
    monkeypatch.setattr(email, "configured", lambda: False)
    monkeypatch.setattr(email, "send", lambda *a, **k: {"sent": False})
    assert client.post("/public/newsletter", json={"email": "Ann@Test.com"}).json() == {"ok": True}
    assert client.post("/public/newsletter", json={"email": "ann@test.com"}).json() == {"ok": True}
    assert client.post("/public/newsletter", json={"email": "bot@test.com", "website": "x"}).json() == {"ok": True}
    assert client.post("/public/newsletter", json={"email": "nope"}).status_code == 422
    assert admin("GET", "/newsletters").json()["subscribers"] == {"subscribed": 0, "pending": 1, "unasked": 1}
    n = admin("POST", "/newsletters", json={"subject": "One", "body": "Hi"}).json()
    r = admin("POST", f"/newsletters/{n['id']}/send")
    assert r.status_code == 409 and "not set up" in r.json()["detail"]


def test_only_confirmed_readers_get_it_once(client, admin, db_session, outbox):
    for who in ("a", "b", "c", "d"):
        client.post("/public/newsletter", json={"email": f"{who}@test.com"})
    client.post("/public/newsletter", json={"email": "a@test.com"})  # no second confirmation right away
    assert len(outbox.sent) == 4 and "https://skept.test/newsletter?confirm=" in outbox.sent[0]["text"]
    tokens = {s.email[0]: s.token for s in db_session.query(NewsletterSubscriber)}
    for who in "abc":
        assert client.post("/public/newsletter/confirm", json={"token": tokens[who]}).json() == {"ok": True}
    assert client.post(f"/public/newsletter/unsubscribe?token={tokens['b']}").json() == {"ok": True}
    assert client.post("/public/newsletter/confirm", json={"token": tokens["b"]}).status_code == 404
    assert client.post("/public/newsletter/unsubscribe?token=whatever123").status_code == 404

    outbox.sent.clear()
    outbox.broken.add("c@test.com")
    n = admin("POST", "/newsletters", json={"subject": "One\nBcc: x@y.z", "body": "# Hi\n\n<script>x</script> [go](https://a.b)"}).json()
    assert n["subject"] == "One Bcc: x@y.z"
    assert admin("POST", f"/newsletters/{n['id']}/send").json()["status"] == "sending"
    issue = lambda: admin("GET", "/newsletters").json()["newsletters"][0]  # noqa: E731
    assert [m["to"] for m in outbox.sent] == ["a@test.com"] and (issue()["status"], issue()["sent_count"]) == ("stopped", 1)
    mail = outbox.sent[0]
    assert "<script>" not in mail["html"] and "<h1>Hi</h1>" in mail["html"] and tokens["a"] in mail["text"]
    assert mail["headers"]["List-Unsubscribe"] == f"<https://skept.test/api/public/newsletter/unsubscribe?token={tokens['a']}>"

    # Sending again reaches only the one who was missed.
    outbox.broken.clear()
    admin("POST", f"/newsletters/{n['id']}/send")
    assert [m["to"] for m in outbox.sent] == ["a@test.com", "c@test.com"] and issue()["status"] == "sent"
    assert admin("POST", f"/newsletters/{n['id']}/send").status_code == 409
    assert admin("PUT", f"/newsletters/{n['id']}", json={"subject": "x"}).status_code == 409
    assert admin("DELETE", f"/subscribers/{db_session.query(NewsletterSubscriber).first().id}").status_code == 204


def test_send_stops_when_the_mail_server_is_down(admin, db_session, outbox):
    readers = [NewsletterSubscriber(email=f"{i}@test.com", status="subscribed", token=f"token-{i}") for i in range(8)]
    n = Newsletter(subject="S", body="B", status="sending")
    db_session.add_all([*readers, n])
    db_session.commit()
    outbox.broken.update(r.email for r in readers)
    newsletter.send_issue(n.id)
    db_session.expire_all()
    assert db_session.get(Newsletter, n.id).status == "stopped" and db_session.query(NewsletterSend).count() == 0


def test_a_due_newsletter_is_a_reminder_not_a_send(admin, db_session, outbox):
    n = admin("POST", "/newsletters", json={"subject": "Later", "body": "x", "action": "schedule", "scheduled_at": _soon()}).json()
    assert admin("GET", "/admin/social/due").json() == {"newsletters": [], "posts": []}
    db_session.get(Newsletter, n["id"]).scheduled_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    assert [x["text"] for x in admin("GET", "/admin/social/due").json()["newsletters"]] == ["Later"]
    assert outbox.sent == []
