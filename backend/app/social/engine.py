"""The hub's one browser: live view for people, and the publisher.

Only one browser session exists at a time, and none when there is nothing to
do. The server is small and shared, and two sessions would fight over memory.
A session is a login, a test run or a post being finished by hand (a person
drives it from the dashboard), or a publish (the hub drives, people can watch).

The browser is ordinary Chromium with Playwright's defaults. It does not hide
that it is automated and does not work around captchas or login checks; those
are for the person at the live view.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Callable

from playwright.async_api import BrowserContext, FileChooser, Page, async_playwright
from playwright.async_api import Error as PlaywrightError
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.security import decrypt_credentials, encrypt_credentials
from app.models import SocialAccount, SocialDelivery, SocialPost, User
from app.services import email
from app.social.platforms import PLATFORMS, Platform
from app.social.recipes import RECIPES, Content, LoginNeeded, StepFailed
from app.social.store import delivery_text, get_settings, media_path, now, refresh_post, utc

logger = logging.getLogger("app.social.engine")

VIEWPORT = {"width": 1280, "height": 800}
IDLE_CLOSE = 10 * 60.0  # nobody touched it
UNWATCHED_CLOSE = 3 * 60.0  # nobody has it open
MAX_LATE = timedelta(hours=6)
MAX_ATTEMPTS = 2
TEST_TEXT = "Test from the social hub. This will not be posted."

# The browser shows outside pages, so it must not reach the stack next to it.
_BLOCKED_HOSTS = ("localhost", "*.localhost", "db", "redis", "api", "worker", "frontend", "social", "caddy",
                  "host.docker.internal", "127.*", "10.*", "192.168.*", "169.254.*",
                  *(f"172.{n}.*" for n in range(16, 32)))
RESOLVER_RULES = ", ".join(f"MAP {h} ~NOTFOUND" for h in _BLOCKED_HOSTS)


class Busy(Exception):
    """The browser is in use."""


@dataclass
class Viewer:
    """One open live view. Only the newest frame matters, so older ones drop."""

    frame: bytes | None = None
    state: dict[str, Any] | None = None
    wake: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class LiveSession:
    account_id: int
    account_name: str
    platform: Platform
    purpose: str  # login | test | finish | publish
    delivery_id: int | None = None
    note: str = ""
    filling: bool = False
    logged_in: bool = False
    closing: bool = False
    page: Page | None = None
    context: BrowserContext | None = None
    browser: Any = None
    cdp: Any = None
    last_frame: bytes | None = None
    viewers: list[Viewer] = field(default_factory=list)
    touched: float = field(default_factory=time.monotonic)
    unwatched_since: float = field(default_factory=time.monotonic)
    tasks: list[asyncio.Task] = field(default_factory=list)

    @property
    def interactive(self) -> bool:
        return self.purpose != "publish" and not self.filling

    def state(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "account_name": self.account_name,
            "platform": self.platform.key,
            "purpose": self.purpose,
            "delivery_id": self.delivery_id,
            "note": self.note,
            "interactive": self.interactive,
            "logged_in": self.logged_in,
            "url": self.page.url if self.page else "",
            **VIEWPORT,
        }


class Engine:
    def __init__(self, session_factory: Callable[[], Session]):
        self.db = session_factory
        self.session: LiveSession | None = None
        self._slot = asyncio.Lock()
        self._playwright: Any = None

    # -- lifecycle ----------------------------------------------------------
    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        self.recover()

    async def stop(self) -> None:
        await self.close_session()
        if self._playwright:
            await self._playwright.stop()

    def recover(self) -> None:
        """Settle deliveries that a restart cut off."""
        with self.db() as db:
            for d in db.query(SocialDelivery).filter(SocialDelivery.status == "running").all():
                if d.submitted_at:
                    self._finish(d, "unconfirmed", "The hub restarted right after pressing Post. Check the account.")
                else:
                    d.status = "pending"
            db.commit()

    # -- browser ------------------------------------------------------------
    async def _launch(self, session: LiveSession, saved: dict | None) -> None:
        # The page's processes get no app secrets in their environment.
        env = {k: os.environ[k] for k in ("DISPLAY", "HOME", "PATH", "LANG", "XAUTHORITY") if k in os.environ}
        session.browser = await self._playwright.chromium.launch(
            headless=False,
            executable_path=os.getenv("SOCIAL_CHROMIUM_PATH") or None,
            env=env,
            args=[f"--host-resolver-rules={RESOLVER_RULES}"],
        )
        # The recipes look for English labels.
        session.context = await session.browser.new_context(
            viewport=VIEWPORT, locale="en-US", storage_state=saved, accept_downloads=False
        )
        session.page = await session.context.new_page()
        session.context.on("page", lambda page: asyncio.ensure_future(self._switch(session, page)))

    async def _switch(self, session: LiveSession, page: Page) -> None:
        """Follow pop-ups (security checks open them) and come back after."""
        previous = session.page
        session.page = page
        page.once("close", lambda _=None: asyncio.ensure_future(self._return(session, page, previous)))
        await self._restart_cast(session)

    async def _return(self, session: LiveSession, closed: Page, previous: Page | None) -> None:
        if session.page is closed and previous and not previous.is_closed() and not session.closing:
            session.page = previous
            await self._restart_cast(session)

    def _load_account(self, account_id: int) -> tuple[LiveSession, dict | None, str | None]:
        with self.db() as db:
            account = db.get(SocialAccount, account_id)
            if account is None or account.platform not in PLATFORMS:
                raise LookupError("Account not found")
            saved = None
            if account.encrypted_session:
                try:
                    saved = decrypt_credentials(account.encrypted_session)
                except Exception:
                    logger.warning("saved login for social account %s can't be read; starting fresh", account_id)
            live = LiveSession(account.id, account.name, PLATFORMS[account.platform], "login")
            return live, saved if isinstance(saved, dict) else None, account.page_url

    async def _open(self, session: LiveSession, saved: dict | None) -> None:
        if self._slot.locked():
            raise Busy()
        await self._slot.acquire()
        self.session = session
        try:
            await self._launch(session, saved)
        except BaseException:
            await self._teardown(session)
            raise
        session.tasks.append(asyncio.create_task(self._tick(session)))

    async def open_live(self, account_id: int, purpose: str, delivery_id: int | None = None) -> LiveSession:
        """Open a session for a person: login, test or finish."""
        session, saved, page_url = self._load_account(account_id)
        session.purpose, session.delivery_id = purpose, delivery_id
        content = None
        if purpose == "finish":
            content = self._content(delivery_id, account_id)
        elif purpose == "test":
            content = self._test_content(session.platform)
        session.filling = content is not None
        session.note = session.platform.login_hint if content is None else "Filling in the post…"
        await self._open(session, saved)
        if content is None:
            session.tasks.append(asyncio.create_task(self._goto(session, session.platform.login_url)))
        else:
            session.tasks.append(asyncio.create_task(self._fill(session, page_url, content)))
        return session

    async def _goto(self, session: LiveSession, url: str) -> None:
        # Without a listener the browser would open a native file dialog.
        session.page.on("filechooser", lambda _chooser: None)
        try:
            await session.page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        except PlaywrightError:
            session.note = "The site did not load. Press reload to try again."

    async def _fill(self, session: LiveSession, page_url: str | None, content: Content) -> None:
        test = session.purpose == "test"
        try:
            await RECIPES[session.platform.key](session.page, page_url, content)
            session.note = (
                "The test worked. The hub can fill in posts here and stopped before the Post button. Close this to discard it."
                if test
                else "Everything is filled in. Check it, then press the post button here."
            )
        except LoginNeeded:
            await self._forget_login(session)
            session.note = "This account is logged out. Log in here, then close."
        except StepFailed as exc:
            session.note = f"{exc}. " + ("Posting to this account will not work yet." if test else "Finish the post here by hand.")
        except PlaywrightError:
            session.note = "The page stopped responding. Finish here by hand, or close and try again."
        finally:
            session.filling = False
            session.touched = time.monotonic()

        async def choose(chooser: FileChooser) -> None:
            try:
                await chooser.set_files([str(f) for f in content.files])
            except PlaywrightError:
                pass

        if session.page and not session.page.is_closed():
            session.page.on("filechooser", lambda c: asyncio.ensure_future(choose(c)))

    async def close_session(self) -> None:
        session = self.session
        if session is not None and not session.closing:
            await self._save_login(session)
            await self._teardown(session)

    async def _teardown(self, session: LiveSession) -> None:
        if session.closing:
            return
        session.closing = True
        for task in session.tasks:
            if task is not asyncio.current_task():
                task.cancel()
        try:
            if session.browser:
                await asyncio.wait_for(session.browser.close(), 15)
        except Exception as exc:
            logger.warning("browser did not close cleanly: %s", type(exc).__name__)
        self.session = None
        self._slot.release()
        for viewer in session.viewers:
            viewer.wake.set()

    # -- login state --------------------------------------------------------
    async def _is_logged_in(self, session: LiveSession) -> bool:
        name, _, value = session.platform.auth_cookie.partition("=")
        for cookie in await session.context.cookies():
            domain = cookie["domain"].lstrip(".")
            if cookie["name"] == name and (domain == session.platform.domain or domain.endswith("." + session.platform.domain)):
                if cookie["value"] and (not value or cookie["value"] == value):
                    return True
        return False

    @staticmethod
    async def _forget_login(session: LiveSession) -> None:
        """Drop a login cookie the site rejected, so it can't pass for a login."""
        try:
            await session.context.clear_cookies(name=session.platform.auth_cookie.partition("=")[0])
        except PlaywrightError:
            pass

    async def _save_login(self, session: LiveSession) -> None:
        """Keep the browser's cookies, encrypted. They also renew on each use."""
        try:
            logged_in = await self._is_logged_in(session)
            state = await session.context.storage_state(indexed_db=True) if logged_in else None
        except Exception as exc:
            logger.warning("could not read login state: %s", type(exc).__name__)
            return
        with self.db() as db:
            account = db.get(SocialAccount, session.account_id)
            if account is None:
                return
            if state:
                account.encrypted_session = encrypt_credentials(state)
                account.session_saved_at = now()
                account.status = "connected"
            elif account.encrypted_session:
                account.status = "needs_login"
            db.commit()

    async def _tick(self, session: LiveSession) -> None:
        """Refresh the state viewers see, and close sessions people left open."""
        while not session.closing:
            await asyncio.sleep(1.0)
            try:
                session.logged_in = await self._is_logged_in(session)
            except PlaywrightError:
                pass
            self._broadcast_state(session)
            if not session.interactive:
                continue
            idle = time.monotonic() - session.touched
            unwatched = 0 if session.viewers else time.monotonic() - max(session.unwatched_since, session.touched)
            if idle > IDLE_CLOSE or unwatched > UNWATCHED_CLOSE:
                asyncio.ensure_future(self.close_session())
                return

    # -- live view ----------------------------------------------------------
    def _broadcast_state(self, session: LiveSession) -> None:
        state = session.state()
        for viewer in session.viewers:
            viewer.state = state
            viewer.wake.set()

    async def add_viewer(self, session: LiveSession) -> Viewer:
        viewer = Viewer(frame=session.last_frame, state=session.state())
        viewer.wake.set()
        session.viewers.append(viewer)
        if len(session.viewers) == 1:
            await self._restart_cast(session)
        return viewer

    async def remove_viewer(self, session: LiveSession, viewer: Viewer) -> None:
        if viewer in session.viewers:
            session.viewers.remove(viewer)
        if not session.viewers:
            session.unwatched_since = time.monotonic()
            await self._stop_cast(session)

    async def _stop_cast(self, session: LiveSession) -> None:
        cdp, session.cdp = session.cdp, None
        if cdp:
            try:
                await cdp.send("Page.stopScreencast")
                await cdp.detach()
            except PlaywrightError:
                pass

    async def _restart_cast(self, session: LiveSession) -> None:
        """Stream the current page. Runs only while someone is watching."""
        await self._stop_cast(session)
        if not session.viewers or session.closing or session.page is None:
            return
        try:
            cdp = await session.context.new_cdp_session(session.page)
            session.cdp = cdp

            def on_frame(event: dict) -> None:
                session.last_frame = base64.b64decode(event["data"])
                for viewer in session.viewers:
                    viewer.frame = session.last_frame
                    viewer.wake.set()
                asyncio.ensure_future(ack(event["sessionId"]))

            async def ack(frame_id: int) -> None:
                try:
                    await cdp.send("Page.screencastFrameAck", {"sessionId": frame_id})
                except PlaywrightError:
                    pass

            cdp.on("Page.screencastFrame", on_frame)
            await cdp.send(
                "Page.startScreencast",
                {"format": "jpeg", "quality": 60, "maxWidth": VIEWPORT["width"], "maxHeight": VIEWPORT["height"]},
            )
        except PlaywrightError as exc:
            logger.warning("live view did not start: %s", type(exc).__name__)

    async def handle_input(self, session: LiveSession, msg: dict[str, Any]) -> None:
        """One mouse or keyboard event from a viewer. Never logged: it may be a password."""
        page = session.page
        if not session.interactive or session.closing or page is None or page.is_closed():
            return
        kind = msg.get("t")
        if kind != "move":
            session.touched = time.monotonic()
        try:
            if kind in ("move", "down", "up", "wheel"):
                px = min(max(float(msg.get("x", 0)), 0), VIEWPORT["width"] - 1)
                py = min(max(float(msg.get("y", 0)), 0), VIEWPORT["height"] - 1)
                await page.mouse.move(px, py)
                button = "right" if msg.get("b") == 2 else "left"
                if kind == "down":
                    await page.mouse.down(button=button, click_count=min(max(int(msg.get("n", 1)), 1), 3))
                elif kind == "up":
                    await page.mouse.up(button=button, click_count=min(max(int(msg.get("n", 1)), 1), 3))
                elif kind == "wheel":
                    await page.mouse.wheel(float(msg.get("dx", 0)), float(msg.get("dy", 0)))
            elif kind == "key":
                key = str(msg.get("k", ""))[:32]
                if key:
                    await page.keyboard.press(key)
            elif kind == "text":
                text = str(msg.get("s", ""))[:10_000]
                if len(text) == 1 and text.isascii() and text.isprintable():
                    await page.keyboard.press(text if text != " " else "Space")
                elif text:
                    await page.keyboard.insert_text(text)
            elif kind == "back":
                await page.go_back(wait_until="commit", timeout=10_000)
            elif kind == "reload":
                await page.reload(wait_until="commit", timeout=30_000)
            elif kind == "home":
                await page.goto(f"https://www.{session.platform.domain}/", wait_until="commit", timeout=30_000)
        except (PlaywrightError, TypeError, ValueError) as exc:
            logger.debug("live input %s ignored: %s", kind, type(exc).__name__)

    # -- content ------------------------------------------------------------
    def _content(self, delivery_id: int | None, account_id: int) -> Content:
        with self.db() as db:
            d = db.get(SocialDelivery, delivery_id) if delivery_id else None
            if d is None or d.account_id != account_id:
                raise LookupError("Post not found")
            return self._content_of(d)

    @staticmethod
    def _content_of(d: SocialDelivery) -> Content:
        media = d.post.media or []
        return Content(
            text=delivery_text(d.post, d.body_override).strip(),
            title=(d.post.title or "").strip(),
            link=(d.post.link or "").strip(),
            files=[media_path(m["id"]) for m in media],
            has_video=any(m.get("kind") == "video" for m in media),
        )

    @staticmethod
    def _test_content(platform: Platform) -> Content | None:
        if not platform.allow_images:
            return Content(text=TEST_TEXT, files=[_sample("sample.mp4")], has_video=True)
        files = [_sample("sample.png")] if platform.media_required else []
        return Content(text=TEST_TEXT, title="Test", files=files)

    # -- publisher ----------------------------------------------------------
    async def run_publisher(self, poll_seconds: float = 5.0) -> None:
        while True:
            try:
                if not await self.publish_next():
                    await asyncio.sleep(poll_seconds)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("publisher step failed")
                await asyncio.sleep(poll_seconds)

    async def publish_next(self) -> bool:
        """Handle the next due delivery. False when there is nothing to do now."""
        if self._slot.locked():
            return False
        with self.db() as db:
            if get_settings(db).paused:
                return False
            d = (
                db.query(SocialDelivery)
                .join(SocialPost)
                .filter(
                    SocialDelivery.status == "pending",
                    SocialPost.status == "scheduled",
                    SocialPost.scheduled_at <= now(),
                )
                .order_by(SocialPost.scheduled_at, SocialDelivery.id)
                .first()
            )
            if d is None:
                return False
            # Claim it, so an edit or unschedule that got there first wins.
            claimed = db.execute(
                update(SocialDelivery)
                .where(SocialDelivery.id == d.id, SocialDelivery.status == "pending")
                .values(status="running", attempts=SocialDelivery.attempts + 1, detail=None, submitted_at=None)
            ).rowcount
            db.commit()
            if not claimed:
                return True
            db.refresh(d)
            if now() - utc(d.post.scheduled_at) > MAX_LATE:
                self._finish(d, "failed", "The hub was off or paused when this was due. Retry to post it now.")
            elif d.account.status != "connected":
                self._finish(d, "failed", f"{d.account.name} is logged out. Log in, then retry.")
            elif d.account.publish_mode == "review":
                self._finish(d, "waiting", "Ready for you to check and post.")
            else:
                delivery_id, account_id = d.id, d.account_id
                try:
                    content = self._content_of(d)
                    if any(not f.exists() for f in content.files):
                        raise FileNotFoundError
                except (FileNotFoundError, ValueError, KeyError):
                    self._finish(d, "failed", "A media file is missing. Add it again.")
                    content = None
                if content is not None:
                    db.expunge_all()
                    db.close()
                    await self._publish(delivery_id, account_id, content)
                    return True
            db.commit()
            self._notify(db, d)
        return True

    async def _publish(self, delivery_id: int, account_id: int, content: Content) -> None:
        session, saved, page_url = self._load_account(account_id)
        session.purpose, session.delivery_id, session.note = "publish", delivery_id, "Publishing…"
        status, detail, url, shot = "failed", "", None, None
        submitted = False
        try:
            await self._open(session, saved)
            session.page.on("filechooser", lambda _chooser: None)
            ready = await RECIPES[session.platform.key](session.page, page_url, content)
            shot = await self._shot(session)
            if not self._mark_submitted(delivery_id):
                return  # paused at the last moment; it goes back in the queue
            submitted = True
            await ready.submit.click(timeout=15_000)
            url = await ready.confirm()
            shot = await self._shot(session) or shot
            if url is None:
                status = "unconfirmed"
                detail = f"The hub pressed Post but {session.platform.label} never confirmed it. Check the account before retrying."
            else:
                status = "published"
        except Busy:
            self._requeue(delivery_id)
            return
        except LoginNeeded:
            detail = f"{session.account_name} is logged out. Log in, then retry."
            # The site no longer accepts this cookie; without it the account
            # is saved as needing a login.
            await self._forget_login(session)
        except StepFailed as exc:
            detail = f"{exc}. Nothing was posted."
        except Exception as exc:
            logger.warning("publishing delivery %s broke: %s", delivery_id, type(exc).__name__)
            if submitted:
                status, detail = "unconfirmed", "The browser stopped right after pressing Post. Check the account before retrying."
            else:
                detail = "The browser stopped before posting. Nothing was posted."
        finally:
            if status == "failed" and self.session is session:
                shot = await self._shot(session) or shot
            if self.session is session:
                await self._save_login(session)
                await self._teardown(session)

        with self.db() as db:
            d = db.get(SocialDelivery, delivery_id)
            if d is None:
                return
            d.screenshot = shot
            retryable = status == "failed" and d.attempts < MAX_ATTEMPTS and d.account.status == "connected"
            if retryable:
                d.status, d.detail = "pending", detail
            else:
                self._finish(d, status, detail)
                d.external_url = (url or None) if status == "published" else None
                if status == "published":
                    d.account.last_published_at = now()
            db.commit()
            if not retryable:
                self._notify(db, d)

    def _mark_submitted(self, delivery_id: int) -> bool:
        """Record that Post is about to be pressed, unless the hub was paused."""
        with self.db() as db:
            if get_settings(db).paused:
                self._requeue(delivery_id)
                return False
            d = db.get(SocialDelivery, delivery_id)
            if d is None:
                return False
            d.submitted_at = now()
            db.commit()
            return True

    def _requeue(self, delivery_id: int) -> None:
        with self.db() as db:
            d = db.get(SocialDelivery, delivery_id)
            if d:
                d.status, d.attempts = "pending", max(0, d.attempts - 1)
                db.commit()

    @staticmethod
    def _finish(d: SocialDelivery, status: str, detail: str) -> None:
        d.status, d.detail = status, detail or None
        d.finished_at = None if status == "waiting" else now()
        refresh_post(d.post)

    @staticmethod
    async def _shot(session: LiveSession) -> bytes | None:
        try:
            return await session.page.screenshot(type="jpeg", quality=55, timeout=10_000)
        except Exception:
            return None

    @staticmethod
    def _notify(db: Session, d: SocialDelivery) -> None:
        """Email whoever made the post when it needs them (if SMTP is set up)."""
        if d.status not in ("failed", "unconfirmed", "waiting"):
            return
        author = db.get(User, d.post.created_by) if d.post.created_by else None
        if author is None:
            return
        subject = f"Social hub: {d.account.name} needs you"
        body = f"{d.detail}\n\nPost: {delivery_text(d.post, d.body_override)[:200]}\n\nOpen the social hub to sort it out."
        asyncio.get_running_loop().run_in_executor(None, email.send, author.email, subject, body)


def _sample(name: str):
    from pathlib import Path

    return Path(__file__).parent / "samples" / name
