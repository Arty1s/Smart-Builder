"""The hub's one browser, driven by a person from the dashboard.

Only one browser session exists at a time, and only while someone uses it. The
server is small and shared, and two sessions would fight over memory. A session
is either a login or a due post: for a post, the hub fills in the site's form
and the person checks it and presses Post. Nothing here publishes.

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
from typing import Any, Callable

from playwright.async_api import BrowserContext, FileChooser, Page, async_playwright
from playwright.async_api import Error as PlaywrightError
from sqlalchemy.orm import Session

from app.core.security import decrypt_credentials, encrypt_credentials
from app.models import SocialAccount, SocialDelivery
from app.social.platforms import PLATFORMS, Platform
from app.social.recipes import RECIPES, Content, LoginNeeded, StepFailed
from app.social.store import delivery_text, media_path, now

logger = logging.getLogger("app.social.engine")

VIEWPORT = {"width": 1280, "height": 800}
IDLE_CLOSE = 10 * 60.0  # nobody touched it
UNWATCHED_CLOSE = 3 * 60.0  # nobody has it open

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
    purpose: str  # login | finish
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
        return not self.filling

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

    async def stop(self) -> None:
        await self.close_session()
        if self._playwright:
            await self._playwright.stop()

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
        """Open a session for a person: login or finish."""
        session, saved, page_url = self._load_account(account_id)
        session.purpose, session.delivery_id = purpose, delivery_id
        content = None
        if purpose == "finish":
            content = self._content(delivery_id, account_id)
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
        try:
            await RECIPES[session.platform.key](session.page, page_url, content)
            session.note = "Everything is filled in. Check it, then press the post button here."
        except LoginNeeded:
            await self._forget_login(session)
            session.note = "This account is logged out. Log in here, close, then open the post again."
        except StepFailed as exc:
            session.note = f"{exc}. Finish the post here by hand."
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
        )
