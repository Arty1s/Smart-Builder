"""The hub's browser end to end, with stand-in pages instead of real sites.

Runs real Chromium, so it needs Playwright and an X display. CI runs it inside
the social image; elsewhere it is skipped when either is missing.
"""
import asyncio
import json
import os
import re
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("playwright.async_api")
if not os.environ.get("DISPLAY"):
    pytest.skip("needs an X display", allow_module_level=True)

from app.core.security import decrypt_credentials, encrypt_credentials
from app.db import SessionLocal
from app.models import SocialAccount, SocialDelivery, SocialPost
from app.social import store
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
    store.media_dir().mkdir(parents=True)


def seed(platform, *, media=(), logged_in=True, text=TEXT, **account):
    p = PLATFORMS[platform]
    items = []
    for i, ext in enumerate(media):
        media_id = f"{i:032x}.{ext}"
        store.media_path(media_id).write_bytes(b"stand-in")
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


async def finish(rig, account_id, delivery_id):
    session = await rig.open_live(account_id, "finish", delivery_id)
    assert not session.interactive  # nobody types into a form that is being filled in
    for _ in range(200):
        await asyncio.sleep(0.2)
        if session.interactive:
            return session
    raise AssertionError("never finished filling in")


@pytest.mark.parametrize("platform,media", [
    ("linkedin", ["png", "png"]),
    ("linkedin", []),
    ("facebook", ["png"]),
    ("instagram", ["png"]),
    ("x", ["png"]),
    ("tiktok", ["mp4"]),
    ("pinterest", ["png"]),
])
def test_fills_in_and_leaves_post_to_the_person(platform, media):
    aid, did = seed(platform, media=media)

    async def scenario(rig):
        session = await finish(rig, aid, did)
        assert session.note.startswith("Everything is filled in"), session.note
        await asyncio.sleep(0.5)
        assert not rig.posted and delivery(did).status == "pending"
        # The person presses it, and the site gets the whole post.
        await session.page.get_by_role("button", name=re.compile("^(post|share|publish)$", re.I)).last.click()
        await asyncio.sleep(0.8)
        assert len(rig.posted) == 1 and len(rig.posted[0]["files"]) == len(media)
        assert rig.posted[0]["text"].split() == TEXT.split()

    run(scenario)


def test_changed_form_and_expired_login_are_explained():
    aid, did = seed("x", text="hi")

    async def scenario(rig):
        rig.page_override = "<h1>All new design</h1>"
        session = await finish(rig, aid, did)
        assert session.note == "Could not find the post box. Finish the post here by hand."
        await rig.close_session()
        rig.page_override = "<script>if(!location.href.includes('login'))location.replace('https://x.com/i/flow/login')</script>"
        session = await finish(rig, aid, did)
        assert "logged out" in session.note
        await rig.close_session()
        assert delivery(did).account.status == "needs_login"
        assert not rig.posted

    run(scenario)


def test_login_through_the_live_view():
    aid, _ = seed("linkedin", logged_in=False)
    with SessionLocal() as db:
        db.get(SocialAccount, aid).status = "logged_out"
        db.commit()

    async def scenario(rig):
        session = await rig.open_live(aid, "login")
        with pytest.raises(Busy):
            await rig.open_live(aid, "login")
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
