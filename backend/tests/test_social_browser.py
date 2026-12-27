"""The publishing browser end to end, with stand-in pages instead of real sites.

Runs real Chromium, so it needs Playwright and an X display. CI runs it inside
the social image; elsewhere it is skipped when either is missing.
"""
import asyncio
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("playwright.async_api")
if not os.environ.get("DISPLAY"):
    pytest.skip("needs an X display", allow_module_level=True)

from app.core.security import decrypt_credentials, encrypt_credentials
from app.db import SessionLocal
from app.models import SocialAccount, SocialDelivery, SocialPost
from app.social import engine as engine_mod
from app.social import recipes, store
from app.social.engine import Busy, Engine
from app.social.platforms import PLATFORMS
from tests.social_standins import LOGIN, PAGES, html

TEXT = "Big news 🚀\n\nSkept picks the right model. #ai\nTry it"


def _cookie(platform):
    name, _, value = platform.auth_cookie.partition("=")
    return {"name": name, "value": value or "tok", "domain": "." + platform.domain, "path": "/",
            "expires": datetime.now(timezone.utc).timestamp() + 9e5, "httpOnly": False, "secure": False, "sameSite": "Lax"}


class Rig(Engine):
    """The real engine, with the network swapped for the stand-ins."""

    def __init__(self):
        super().__init__(SessionLocal)
        self.posted, self.script, self.page_override = [], "", None

    async def _launch(self, session, saved):
        await super()._launch(session, saved)

        async def serve(route):
            url = route.request.url
            if url.endswith("/__posted"):
                self.posted.append(json.loads(route.request.post_data))
                return await route.fulfill(body="ok")
            p = session.platform
            if "login" in url:
                body = LOGIN % (p.auth_cookie if "=" in p.auth_cookie else p.auth_cookie + "=tok", p.domain)
            else:
                body = self.page_override or PAGES[p.key]
            await route.fulfill(body=html(body, self.script), content_type="text/html")

        await session.context.route("**/*", serve)


@pytest.fixture(autouse=True)
def _fast(monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.setattr(recipes, "STEP_TIMEOUT", 6.0)
    monkeypatch.setattr(recipes, "CONFIRM_TIMEOUT", 4.0)
    store.media_dir().mkdir(parents=True)


def seed(platform, *, media=(), logged_in=True, text=TEXT, **account):
    p = PLATFORMS[platform]
    items = []
    for i, ext in enumerate(media):
        media_id = f"{i:032x}.{ext}"
        store.media_path(media_id).write_bytes(engine_mod._sample("sample.mp4" if ext == "mp4" else "sample.png").read_bytes())
        items.append({"id": media_id, "kind": "video" if ext == "mp4" else "image"})
    with SessionLocal() as db:
        a = SocialAccount(platform=platform, name="Skept", status="connected", **account)
        if logged_in:
            a.encrypted_session = encrypt_credentials({"cookies": [_cookie(p)], "origins": []})
        post = SocialPost(body=text, title="A title", link="https://skept.test/", media=items, status="scheduled",
                          scheduled_at=datetime.now(timezone.utc) - timedelta(seconds=5))
        post.deliveries.append(SocialDelivery(account=a, status="pending", attempts=0))
        db.add(post)
        db.commit()
        return a.id, post.deliveries[0].id


def delivery(delivery_id):
    with SessionLocal() as db:
        d = db.get(SocialDelivery, delivery_id)
        d.post, d.account  # load
        db.expunge_all()
        return d


def run(scenario):
    async def main():
        rig = Rig()
        await rig.start()
        try:
            await scenario(rig)
        finally:
            await rig.stop()

    asyncio.run(asyncio.wait_for(main(), 90))


@pytest.mark.parametrize("platform,media,url", [
    ("linkedin", ["png", "png"], "https://www.linkedin.com/feed/update/urn:li:share:77"),
    ("linkedin", [], "https://www.linkedin.com/feed/update/urn:li:share:77"),
    ("facebook", ["png"], None),
    ("instagram", ["png"], None),
    ("x", ["png"], "https://x.com/skept/status/42"),
    ("tiktok", ["mp4"], None),
    ("pinterest", ["png"], "https://www.pinterest.com/pin/9"),
])
def test_publishes(platform, media, url):
    _, did = seed(platform, media=media)

    async def scenario(rig):
        assert await rig.publish_next()
        d = delivery(did)
        assert (d.status, d.detail) == ("published", None)
        assert d.external_url == url and d.submitted_at and d.screenshot[:2] == b"\xff\xd8"
        assert d.post.status == "done" and d.account.last_published_at
        assert len(rig.posted) == 1 and len(rig.posted[0]["files"]) == len(media)
        assert rig.posted[0]["text"].split() == TEXT.split()
        assert rig.session is None and not await rig.publish_next()

    run(scenario)


def test_missing_confirmation_is_never_retried():
    _, did = seed("x", text="hi")

    async def scenario(rig):
        rig.script = "window.MUTE=1"
        await rig.publish_next()
        assert delivery(did).status == "unconfirmed"
        assert not await rig.publish_next()
        assert len(rig.posted) == 1

    run(scenario)


def test_changed_form_fails_without_posting():
    _, did = seed("x", text="hi")

    async def scenario(rig):
        rig.page_override = "<h1>All new design</h1>"
        await rig.publish_next()
        assert delivery(did).status == "pending"  # one more go
        await rig.publish_next()
        d = delivery(did)
        assert d.status == "failed" and d.detail == "Could not find the post box. Nothing was posted."
        assert d.screenshot and not d.submitted_at and not rig.posted

    run(scenario)


def test_pause_review_late_and_logged_out():
    _, paused = seed("x", text="hi")

    async def scenario(rig):
        with SessionLocal() as db:
            store.get_settings(db).paused = True
            db.commit()
        assert not await rig.publish_next()
        # Paused while the form was being filled in: it goes back in the queue.
        with SessionLocal() as db:
            db.get(SocialDelivery, paused).status = "running"
            db.commit()
        assert not rig._mark_submitted(paused)
        assert delivery(paused).status == "pending" and not delivery(paused).submitted_at
        with SessionLocal() as db:
            store.get_settings(db).paused = False
            db.get(SocialDelivery, paused).post.scheduled_at = datetime.now(timezone.utc) - timedelta(hours=7)
            db.commit()
        await rig.publish_next()
        assert delivery(paused).status == "failed"

        _, review = seed("x", text="hi", publish_mode="review")
        await rig.publish_next()
        assert delivery(review).status == "waiting" and delivery(review).post.status == "scheduled"

        aid, out = seed("x", text="hi")
        rig.page_override = "<script>if(!location.href.includes('login'))location.replace('https://x.com/i/flow/login')</script>"
        await rig.publish_next()
        d = delivery(out)
        assert d.status == "failed" and d.account.status == "needs_login" and "logged out" in d.detail
        assert not rig.posted

    run(scenario)


def test_restart_recovery():
    _, before = seed("x")
    _, after = seed("x")
    with SessionLocal() as db:
        for did, submitted in ((before, None), (after, datetime.now(timezone.utc))):
            d = db.get(SocialDelivery, did)
            d.status, d.submitted_at = "running", submitted
        db.commit()
    Engine(SessionLocal).recover()
    assert delivery(before).status == "pending"
    assert delivery(after).status == "unconfirmed"


def test_login_through_the_live_view():
    aid, _ = seed("linkedin", logged_in=False)
    with SessionLocal() as db:
        db.get(SocialAccount, aid).status = "logged_out"
        db.commit()

    async def scenario(rig):
        session = await rig.open_live(aid, "login")
        with pytest.raises(Busy):
            await rig.open_live(aid, "login")
        assert not await rig.publish_next()  # one browser at a time
        viewer = await rig.add_viewer(session)
        await asyncio.sleep(2)
        assert viewer.frame[:2] == b"\xff\xd8" and viewer.state["interactive"]

        async def tap(x, y):
            for t in ("down", "up"):
                await rig.handle_input(session, {"t": t, "x": x, "y": y})

        await tap(200, 120)
        await rig.handle_input(session, {"t": "text", "s": "me@skept.test"})
        await tap(200, 180)
        for ch in "pa ss!1":
            await rig.handle_input(session, {"t": "text", "s": ch})
        for bad in ({"t": "key", "k": "Nope"}, {"t": "down", "x": "a"}, {"t": "zzz"}, {}):
            await rig.handle_input(session, bad)
        await rig.handle_input(session, {"t": "key", "k": "Enter"})
        await asyncio.sleep(1.5)
        assert session.logged_in
        await rig.close_session()
        with SessionLocal() as db:
            a = db.get(SocialAccount, aid)
            assert a.status == "connected" and b"li_at" not in a.encrypted_session
            assert "li_at" in json.dumps(decrypt_credentials(a.encrypted_session))

    run(scenario)


def test_finish_by_hand_and_test_run_never_press_post():
    aid, did = seed("x", text="hi", publish_mode="review")

    async def scenario(rig):
        await rig.publish_next()
        for purpose, d, note, text in (("finish", did, "Everything is filled in", "hi"), ("test", None, "The test worked", "Test from")):
            session = await rig.open_live(aid, purpose, d)
            assert not session.interactive
            for _ in range(60):
                await asyncio.sleep(0.2)
                if session.interactive:
                    break
            assert session.note.startswith(note), session.note
            assert text in await session.page.locator("[contenteditable]").inner_text()
            await rig.close_session()
        assert not rig.posted and delivery(did).status == "waiting"

    run(scenario)


def test_browser_cannot_reach_the_stack_next_to_it():
    from playwright.async_api import Error

    aid, _ = seed("x")

    async def scenario(rig):
        session = await rig.open_live(aid, "login")
        await session.context.unroute_all()
        for url in ("http://127.0.0.1:8100/health", "http://localhost:8100/", "http://db:5432/", "http://172.18.0.2/", "http://169.254.169.254/"):
            with pytest.raises(Error, match="ERR_NAME_NOT_RESOLVED|ERR_ADDRESS|ERR_BLOCKED"):
                await session.page.goto(url, timeout=5000)

    run(scenario)
