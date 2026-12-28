"""Social hub admin API: access, accounts, posts, media and the live-view ticket."""
from datetime import datetime, timedelta, timezone

import pytest

from app.models import SocialAccount, SocialDelivery
from app.social import store
from app.social.platforms import PLATFORMS, check_content, clean_page_url

pytestmark = pytest.mark.mock

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
MP4 = b"\0\0\0\x20ftypisom" + b"\0" * 64
API = "/admin/social"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setenv("SOCIAL_BROWSER_URL", "http://127.0.0.1:9")  # nothing listens


@pytest.fixture
def hub(client, admin_token, db_session):
    class Hub:
        def call(self, method, path="", **kw):
            return client.request(method, API + path, headers=_h(admin_token), **kw)

        def account(self, platform="linkedin", status="connected", **kw):
            a = SocialAccount(platform=platform, name=f"Skept {platform}", status=status, **kw)
            db_session.add(a)
            db_session.commit()
            return a.id

        def delivery(self, delivery_id):
            db_session.expire_all()
            return db_session.get(SocialDelivery, delivery_id)

        def upload(self, data=PNG):
            return self.call("POST", "/media?name=pic.png", content=data)

    h = Hub()
    h.db = db_session
    return h


def test_only_platform_admins(client, user_token, admin_token, monkeypatch):
    for method, path in [("GET", ""), ("GET", "/posts"), ("POST", "/accounts"), ("POST", "/session"),
                         ("POST", "/live-ticket"), ("POST", "/media"), ("GET", "/due"),
                         ("POST", "/deliveries/1/resolve"), ("GET", f"/media/{'a' * 32}.png")]:
        assert client.request(method, API + path, headers=_h(user_token)).status_code == 403, path
        # 403 when the CSRF check answers before the login check does.
        assert client.request(method, API + path).status_code in (401, 403), path
    # Patched where it is read: other tests reload app.core.config, which leaves
    # app.core.config.settings a different object from the one in use.
    from app.api.platform_analytics import settings

    monkeypatch.setattr(settings, "PLATFORM_ADMIN_EMAILS", "someone-else@test.com")
    assert client.get(API, headers=_h(admin_token)).status_code == 403


def test_overview_never_returns_the_saved_login(hub):
    hub.account(encrypted_session=b"SECRET-COOKIES")
    r = hub.call("GET")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["browser"] == {"online": False, "session": None}
    assert d["accounts"][0]["status"] == "connected"
    assert "SECRET" not in r.text and "encrypted" not in r.text and "auth_cookie" not in r.text


def test_account_page_link_must_be_on_the_platform(hub):
    bad = ["https://evil.com/linkedin.com", "http://www.linkedin.com/company/1", "https://linkedin.com.evil.com/x",
           "https://linkedin.com@evil.com/", "javascript:alert(1)"]
    for url in bad:
        r = hub.call("POST", "/accounts", json={"platform": "linkedin", "name": "A", "page_url": url})
        assert r.status_code == 422, url
    r = hub.call("POST", "/accounts", json={"platform": "linkedin", "name": "A", "page_url": "www.linkedin.com/company/1/"})
    assert r.status_code == 201 and r.json()["page_url"] == "https://www.linkedin.com/company/1"
    assert clean_page_url(PLATFORMS["x"], "") is None


def test_draft_schedule_edit_and_unschedule(hub):
    a, b = hub.account(), hub.account("x")
    r = hub.call("POST", "/posts", json={"body": "Hello", "targets": [{"account_id": a}, {"account_id": b, "body": "Hi X"}]})
    assert r.status_code == 201, r.text
    post = r.json()
    assert post["status"] == "draft" and [d["body_override"] for d in post["deliveries"]] == [None, "Hi X"]

    when = datetime.now(timezone.utc) + timedelta(days=1)
    r = hub.call("PUT", f"/posts/{post['id']}", json={
        "body": "Hello 2", "targets": [{"account_id": a}], "action": "schedule", "scheduled_at": when.isoformat()})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "scheduled" and len(r.json()["deliveries"]) == 1
    assert hub.call("POST", f"/posts/{post['id']}/unschedule").json()["status"] == "draft"
    assert hub.call("DELETE", f"/posts/{post['id']}").status_code == 204
    assert hub.call("GET", "/posts").json() == []


def test_ten_posts_over_fifty_days_and_moving_one(hub):
    a = hub.account()
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    days = [0, 2, 5, 9, 14, 20, 27, 35, 42, 50]
    ids = [
        hub.call("POST", "/posts", json={
            "body": f"Day {d}", "targets": [{"account_id": a}], "action": "schedule",
            "scheduled_at": (start + timedelta(days=d)).isoformat(),
        }).json()["id"]
        for d in days
    ]
    posts = hub.call("GET", "/posts").json()
    assert len(posts) == 10 and {p["status"] for p in posts} == {"scheduled"}
    assert hub.call("GET", "/due").json()["posts"] == []

    def move(post_id, when):
        return hub.call("POST", f"/posts/{post_id}/move", json={"scheduled_at": when.isoformat()})

    later = start + timedelta(days=60)
    assert datetime.fromisoformat(move(ids[1], later).json()["scheduled_at"]) == later
    assert move(ids[1], start - timedelta(days=1)).status_code == 422
    hub.call("POST", f"/posts/{ids[2]}/unschedule")
    assert move(ids[2], later).status_code == 409


def test_planning_checks_every_account_and_needs_no_login(hub):
    x, ig, off = hub.account("x"), hub.account("instagram"), hub.account("facebook", status="logged_out")
    r = hub.call("POST", "/posts", json={
        "body": "y" * 281, "targets": [{"account_id": i} for i in (x, ig, off)], "action": "now"})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "1 characters over the 280" in detail and "needs an image or video" in detail and "facebook" not in detail
    # A logged-out account can still be planned for: posting by hand needs no login here.
    r = hub.call("POST", "/posts", json={"body": "a", "targets": [{"account_id": off}], "action": "now"})
    assert r.status_code == 201 and r.json()["status"] == "scheduled"
    hub.call("DELETE", f"/posts/{r.json()['id']}")
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    r = hub.call("POST", "/posts", json={"body": "a", "targets": [{"account_id": x}], "action": "schedule", "scheduled_at": past})
    assert r.status_code == 422
    assert hub.call("GET", "/posts").json() == []


def test_content_rules():
    img, vid = {"kind": "image"}, {"kind": "video"}
    assert check_content(PLATFORMS["tiktok"], "a", None, [img])
    assert check_content(PLATFORMS["pinterest"], "a", None, [img]) == ["needs a title"]
    assert check_content(PLATFORMS["x"], "a", None, [img] * 5)
    assert check_content(PLATFORMS["linkedin"], "a", None, [img, vid])
    assert check_content(PLATFORMS["linkedin"], "", None, [vid]) == []


def test_due_until_a_person_says_so(hub):
    a, b = hub.account(), hub.account("x")
    targets = [{"account_id": a}, {"account_id": b}]
    soon = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    hub.call("POST", "/posts", json={"body": "Later", "targets": targets, "action": "schedule", "scheduled_at": soon})
    hub.call("POST", "/posts", json={"body": "Draft", "targets": targets})
    post = hub.call("POST", "/posts", json={"body": "Hello", "targets": targets, "action": "now"}).json()
    due = lambda: [p["text"] for p in hub.call("GET", "/due").json()["posts"]]  # noqa: E731
    first, second = (d["id"] for d in post["deliveries"])
    resolve = lambda d, o: hub.call("POST", f"/deliveries/{d}/resolve", json={"outcome": o}).json()  # noqa: E731
    assert due() == ["Hello"]
    # A state left over from when the hub posted by itself still counts as open.
    hub.delivery(second).status = "unconfirmed"
    hub.db.commit()
    assert resolve(first, "published")["status"] == "scheduled" and due() == ["Hello"]
    assert hub.call("PUT", f"/posts/{post['id']}", json={"body": "new"}).status_code == 409
    assert hub.call("POST", f"/posts/{post['id']}/unschedule").status_code == 409
    done = resolve(second, "skipped")
    assert done["status"] == "done" and [d["status"] for d in done["deliveries"]] == ["published", "skipped"] and due() == []
    assert resolve(second, "pending")["status"] == "scheduled" and due() == ["Hello"]
    assert hub.db.get(SocialAccount, a).last_published_at


def test_deleting_an_account_keeps_the_post(hub):
    a = hub.account()
    post = hub.call("POST", "/posts", json={"body": "Hello", "targets": [{"account_id": a}], "action": "now"}).json()
    assert hub.call("DELETE", f"/accounts/{a}").status_code == 204
    [left] = hub.call("GET", "/posts").json()
    assert left["id"] == post["id"] and left["deliveries"] == [] and left["status"] == "draft"


def test_media_is_checked_by_content_and_cleaned_up(hub, monkeypatch):
    assert hub.upload(b"<html><script>alert(1)</script>").status_code == 415
    assert hub.upload(b"\0\0\0\x20ftypheic" + b"\0" * 20).status_code == 415
    assert hub.upload(MP4).json()["kind"] == "video"
    # Past the 2 MB limit that applies to every other endpoint.
    big = hub.upload(PNG + b"\0" * (3 * 1024 * 1024))
    assert big.status_code == 201, big.text
    monkeypatch.setattr("app.api.social.MAX_MEDIA_BYTES", 10)
    assert hub.upload().status_code == 413
    monkeypatch.undo()


def test_media_lifecycle(hub):
    m = hub.upload().json()
    r = hub.call("GET", f"/media/{m['id']}")
    assert r.content == PNG and r.headers["content-type"] == "image/png" and r.headers["x-content-type-options"] == "nosniff"
    assert hub.call("GET", f"/media/{m['id']}?download=true").headers["content-disposition"].startswith("attachment")
    for bad in ("..%2f..%2fapp.db", "x.png", "a" * 32 + ".html"):
        assert hub.call("GET", f"/media/{bad}").status_code == 404
    post = hub.call("POST", "/posts", json={"body": "a", "media": [m["id"]]}).json()
    copy = hub.call("POST", "/posts", json={"body": "b", "media": [m["id"]]}).json()
    assert hub.call("DELETE", f"/posts/{post['id']}").status_code == 204
    assert store.media_path(m["id"]).exists()  # the other post still uses it
    hub.call("DELETE", f"/posts/{copy['id']}")
    assert not store.media_path(m["id"]).exists()
    assert not list(store.media_dir().glob("*.part"))


def test_browser_offline_is_a_clear_error(hub):
    a = hub.account()
    r = hub.call("POST", "/session", json={"account_id": a, "purpose": "login"})
    assert r.status_code == 503 and "not running" in r.json()["detail"]


def test_live_ticket(hub, client, user_token, admin_token, monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    ticket = hub.call("POST", "/live-ticket").json()["ticket"]
    uid = store.read_ticket(ticket)
    assert uid
    # An access token is not a ticket, and a ticket is not an access token.
    assert store.read_ticket(admin_token) is None
    assert client.get(API, headers=_h(ticket)).status_code == 401
    monkeypatch.setattr(store, "TICKET_TTL_SECONDS", -1)
    assert store.read_ticket(ticket) is None
    for bad in ("", "nope", ticket):
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(f"{API}/live?ticket={bad}"):
                pass
        assert exc.value.code == 4401
