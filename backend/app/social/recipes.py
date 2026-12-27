"""How to fill in each platform's own "new post" form.

A recipe opens the form, adds the media and text, and hands back the button
that publishes it. It never presses that button: the engine does, after it has
recorded that it is about to, or a person does in the live view.

Every element is looked up through a few alternatives, because these sites
change their markup often. When none matches, ``StepFailed`` names the step in
words the dashboard can show. Nothing has been posted at that point.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Sequence

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

STEP_TIMEOUT = 25.0
UPLOAD_TIMEOUT = 300.0
CONFIRM_TIMEOUT = 90.0


class StepFailed(Exception):
    """A step of the form could not be completed. Nothing was posted."""


class LoginNeeded(Exception):
    """The platform sent us to its login page."""


@dataclass
class Content:
    text: str
    title: str = ""
    link: str = ""
    files: list[Path] = field(default_factory=list)
    has_video: bool = False


@dataclass
class Ready:
    """The form is filled in. ``confirm`` returns the post's link ("" if the
    platform doesn't show one), or None if it never said the post went out."""

    submit: Locator
    confirm: Callable[[], Awaitable[str | None]]


def rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------
async def _visible(locator: Locator) -> Locator | None:
    """First visible match, or None. Tolerates the page changing underneath."""
    try:
        for i in range(min(await locator.count(), 5)):
            item = locator.nth(i)
            if await item.is_visible():
                return item
    except PlaywrightError:
        pass
    return None


async def find(options: Sequence[Locator], what: str, timeout: float = STEP_TIMEOUT) -> Locator:
    deadline = time.monotonic() + timeout
    while True:
        for option in options:
            hit = await _visible(option)
            if hit is not None:
                return hit
        if time.monotonic() >= deadline:
            raise StepFailed(f"Could not find {what}")
        await asyncio.sleep(0.25)


async def click(options: Sequence[Locator], what: str, timeout: float = STEP_TIMEOUT) -> None:
    target = await find(options, what, timeout)
    try:
        await target.click(timeout=10_000)
    except PlaywrightError as exc:
        raise StepFailed(f"Could not press {what}") from exc


async def click_if_there(options: Sequence[Locator], timeout: float = 2.0) -> bool:
    try:
        await click(options, "optional control", timeout)
        return True
    except StepFailed:
        return False


async def wait_enabled(button: Locator, what: str, timeout: float) -> None:
    """Platforms keep the publish button off until uploads finish."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if await button.is_enabled() and (await button.get_attribute("aria-disabled")) != "true":
                return
        except PlaywrightError:
            pass
        await asyncio.sleep(0.5)
    raise StepFailed(f"{what} never became available. The upload may have been rejected.")


async def attach(page: Page, files: list[Path], inputs: Locator, triggers: Sequence[Locator] = ()) -> None:
    """Give the files to the form's upload field, opening it first if needed."""
    if triggers and await inputs.count() == 0:
        trigger = await find(triggers, "the button that adds media")
        try:
            async with page.expect_file_chooser(timeout=4000) as chooser:
                await trigger.click(timeout=10_000)
            await (await chooser.value).set_files([str(f) for f in files])
            return
        except PlaywrightError:
            pass  # it opened a panel with the field in it instead of a file dialog
    deadline = time.monotonic() + STEP_TIMEOUT
    while await inputs.count() == 0:
        if time.monotonic() >= deadline:
            raise StepFailed("Could not find the upload field")
        await asyncio.sleep(0.25)
    try:
        await inputs.first.set_input_files([str(f) for f in files])
    except PlaywrightError as exc:
        raise StepFailed("The upload field did not accept the files") from exc


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


async def write(page: Page, editor: Locator, text: str, *, clear: bool = False) -> None:
    """Type into a rich text editor and check that the text arrived."""
    try:
        await editor.click(timeout=10_000)
        if clear:
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Delete")
        lines = text.replace("\r\n", "\n").split("\n")
        for i, line in enumerate(lines):
            if i:
                await page.keyboard.press("Enter")
            if line:
                await page.keyboard.insert_text(line)
                # A trailing #tag or @name leaves a suggestion list open, and
                # Enter would pick from it. A space closes the list.
                if i < len(lines) - 1 and line.split()[-1:] and line.split()[-1][0] in "#@":
                    await page.keyboard.insert_text(" ")
        await asyncio.sleep(0.4)
        got = await editor.evaluate("e => e.value !== undefined ? e.value : e.innerText")
    except PlaywrightError as exc:
        raise StepFailed("Could not type the text") from exc
    if _squash(got) != _squash(text):
        raise StepFailed("The text in the form does not match the post")


async def wait_any(checks: Sequence[Callable[[], Awaitable[str | None]]], timeout: float) -> str | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for check in checks:
            try:
                result = await check()
            except PlaywrightError:
                result = None
            if result is not None:
                return result
        await asyncio.sleep(0.4)
    return None


def saw(locator: Locator) -> Callable[[], Awaitable[str | None]]:
    async def check() -> str | None:
        return "" if await _visible(locator) else None

    return check


def saw_link(locator: Locator, origin: str) -> Callable[[], Awaitable[str | None]]:
    async def check() -> str | None:
        hit = await _visible(locator)
        if hit is None:
            return None
        href = await hit.get_attribute("href") or ""
        return origin + href if href.startswith("/") else href

    return check


async def open_page(page: Page, url: str) -> None:
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    except PlaywrightError as exc:
        raise StepFailed("The site did not load") from exc
    await asyncio.sleep(1.0)
    if re.search(r"/(login|accounts/login|checkpoint|challenge|authwall|uas/login|i/flow/login)\b", page.url):
        raise LoginNeeded()


# ---------------------------------------------------------------------------
# Platforms
# ---------------------------------------------------------------------------
async def linkedin(page: Page, page_url: str | None, content: Content) -> Ready:
    if page_url:
        base = re.sub(r"(/company/[^/?]+).*", r"\1", page_url)
        await open_page(page, f"{base}/admin/page-posts/published/?share=true")
    else:
        await open_page(page, "https://www.linkedin.com/feed/?shareActive=true")
    editors = [
        page.locator("div.ql-editor[contenteditable=true]"),
        page.get_by_role("textbox", name=rx("text editor for creating content")),
        page.locator("[role=dialog] [contenteditable=true]"),
    ]
    try:
        editor = await find(editors, "the post box", 10)
    except StepFailed:
        await click([page.get_by_role("button", name=rx("^(start a post|create( a post)?)"))], "Start a post")
        editor = await find(editors, "the post box")
    if content.files:
        await attach(
            page,
            content.files,
            page.locator("[role=dialog] input[type=file]"),
            [
                page.get_by_role("button", name=rx("^add (media|a photo|a video)")),
                page.get_by_role("button", name=rx("^(photo|video|media)$")),
            ],
        )
        next_button = await find([page.get_by_role("button", name=rx("^(next|done)$"))], "Next", 60)
        await wait_enabled(next_button, "Next", UPLOAD_TIMEOUT)
        await next_button.click()
        editor = await find(editors, "the post box")
    if content.text:
        await write(page, editor, content.text)
    submit = await find(
        [page.locator("button.share-actions__primary-action"), page.get_by_role("button", name=rx("^post$"))],
        "the Post button",
    )
    await wait_enabled(submit, "Post", UPLOAD_TIMEOUT)

    async def confirm() -> str | None:
        return await wait_any(
            [
                saw_link(page.get_by_role("link", name=rx("^view post")), "https://www.linkedin.com"),
                saw(page.get_by_text(rx("post successful|successfully posted|your post (is|was) "))),
            ],
            CONFIRM_TIMEOUT,
        )

    return Ready(submit, confirm)


async def facebook(page: Page, page_url: str | None, content: Content) -> Ready:
    await open_page(page, page_url or "https://www.facebook.com/me")
    await click(
        [
            page.get_by_role("button", name=rx("what's on your mind|write something|create (a )?post")),
            page.get_by_text(rx("what's on your mind")),
        ],
        "“What's on your mind?”. Check that this login has switched to the page",
    )
    dialog = page.locator("[role=dialog]").filter(has=page.locator("[contenteditable=true]")).last
    editor = await find([dialog.locator("[contenteditable=true][role=textbox]")], "the post box")
    if content.text:
        await write(page, editor, content.text)
    if content.files:
        await attach(
            page,
            content.files,
            dialog.locator("input[type=file]"),
            [dialog.get_by_role("button", name=rx("photo/video")), dialog.get_by_label(rx("photo/video"))],
        )
        # The form shows a preview, with a control to remove it, once it has the files.
        await find(
            [dialog.get_by_role("button", name=rx("remove|edit( all)?$")), dialog.locator("img[src^=blob], video")],
            "the media preview",
            UPLOAD_TIMEOUT,
        )
    posts = [dialog.get_by_role("button", name=rx("^(post|publish)$"))]
    if await _visible(posts[0]) is None:
        await click_if_there([dialog.get_by_role("button", name=rx("^next$"))], 5)
        posts = [page.locator("[role=dialog]").get_by_role("button", name=rx("^(post|publish|share)$"))]
    submit = await find(posts, "the Post button")
    await wait_enabled(submit, "Post", UPLOAD_TIMEOUT)

    async def confirm() -> str | None:
        async def closed() -> str | None:
            # Facebook just closes the form. A form that is still open, or that
            # was replaced by a warning, is not a confirmation.
            if await _visible(page.locator("[role=dialog]")) is None and await page.locator("body").count():
                await asyncio.sleep(1.5)
                if await _visible(page.locator("[role=dialog]")) is None:
                    return ""
            return None

        return await wait_any(
            [saw(page.get_by_text(rx("your (post|reel) (is|was|has been) (now )?(published|shared|live)"))), closed],
            CONFIRM_TIMEOUT if not content.has_video else UPLOAD_TIMEOUT,
        )

    return Ready(submit, confirm)


async def instagram(page: Page, page_url: str | None, content: Content) -> Ready:
    await open_page(page, "https://www.instagram.com/")
    await click_if_there([page.get_by_role("button", name=rx("^not now$"))])
    await click(
        [
            page.get_by_role("link", name=rx("^(new post|create)")),
            page.locator("svg[aria-label='New post'], svg[aria-label='Create']"),
            page.get_by_role("button", name=rx("^(new post|create)")),
        ],
        "Create",
    )
    dialog = page.locator("[role=dialog]")
    if await _visible(dialog.get_by_role("button", name=rx("select from computer"))) is None:
        await click_if_there([page.get_by_role("link", name=rx("^post")), page.get_by_role("button", name=rx("^post"))])
    await find([dialog.get_by_role("button", name=rx("select from (computer|device)"))], "the upload window")
    await attach(
        page,
        content.files,
        dialog.locator("input[type=file]"),
        [dialog.get_by_role("button", name=rx("select from (computer|device)"))],
    )
    await click_if_there([dialog.get_by_role("button", name=rx("^ok$"))], 3)
    # Instagram crops to a square unless told to keep the original shape.
    if await click_if_there([dialog.get_by_role("button", name=rx("select crop"))], 6):
        await click_if_there([dialog.get_by_role("button", name=rx("^original")), dialog.get_by_text(rx("^original$"))])
    captions = [
        dialog.locator("[contenteditable=true][aria-label^='Write a caption']"),
        dialog.locator("textarea[aria-label^='Write a caption']"),
    ]
    for _ in range(3):  # crop, then edit, then the caption
        if await _visible(captions[0]) or await _visible(captions[1]):
            break
        await click([dialog.get_by_role("button", name=rx("^next$"))], "Next", 60)
        await asyncio.sleep(1.0)
    editor = await find(captions, "the caption box")
    if content.text:
        await write(page, editor, content.text)
    submit = await find([dialog.get_by_role("button", name=rx("^share$"))], "the Share button")
    await wait_enabled(submit, "Share", UPLOAD_TIMEOUT)

    async def confirm() -> str | None:
        return await wait_any(
            [saw(page.get_by_text(rx("your (post|reel) has been shared|(post|reel) shared")))],
            UPLOAD_TIMEOUT if content.has_video else CONFIRM_TIMEOUT,
        )

    return Ready(submit, confirm)


async def x(page: Page, page_url: str | None, content: Content) -> Ready:
    await open_page(page, "https://x.com/compose/post")
    editor = await find([page.locator("[data-testid=tweetTextarea_0]")], "the post box")
    if content.files:
        await attach(page, content.files, page.locator("input[data-testid=fileInput]"))
        await find([page.locator("[data-testid=attachments]")], "the media preview", UPLOAD_TIMEOUT)
    if content.text:
        await write(page, editor, content.text)
    submit = await find(
        [page.locator("[data-testid=tweetButton]"), page.locator("[data-testid=tweetButtonInline]")], "the Post button"
    )
    await wait_enabled(submit, "Post", UPLOAD_TIMEOUT)

    async def confirm() -> str | None:
        toast = page.locator("[data-testid=toast]")
        return await wait_any(
            [
                saw_link(toast.locator("a[href*='/status/']"), "https://x.com"),
                saw(toast.filter(has_text=rx("your post was sent"))),
            ],
            CONFIRM_TIMEOUT,
        )

    return Ready(submit, confirm)


async def tiktok(page: Page, page_url: str | None, content: Content) -> Ready:
    await open_page(page, "https://www.tiktok.com/tiktokstudio/upload")
    await attach(page, content.files, page.locator("input[type=file]"))
    editor = await find(
        [page.locator(".public-DraftEditor-content"), page.locator("[contenteditable=true]")],
        "the description box",
        UPLOAD_TIMEOUT,
    )
    await click_if_there([page.get_by_role("button", name=rx("^(got it|cancel|not now)$"))])
    if content.text:
        # TikTok starts the description off with the file name.
        await write(page, editor, content.text, clear=True)
    submit = await find(
        [page.locator("[data-e2e=post_video_button]"), page.get_by_role("button", name=rx("^post$"))],
        "the Post button",
    )
    await wait_enabled(submit, "Post", UPLOAD_TIMEOUT)

    async def confirm() -> str | None:
        async def moved_on() -> str | None:
            return "" if "/tiktokstudio/content" in page.url else None

        return await wait_any(
            [saw(page.get_by_text(rx("your video (has been|was|is being) (uploaded|published|posted)"))), moved_on],
            CONFIRM_TIMEOUT,
        )

    return Ready(submit, confirm)


async def pinterest(page: Page, page_url: str | None, content: Content) -> Ready:
    await open_page(page, "https://www.pinterest.com/pin-creation-tool/")
    await attach(page, content.files, page.locator("input[type=file]"))
    title = await find(
        [page.locator("#storyboard-selector-title"), page.get_by_placeholder(rx("title"))], "the title box", 60
    )
    await write(page, title, content.title)
    if content.text:
        about = await find(
            [
                page.locator("[contenteditable=true][aria-label*='escription']"),
                page.get_by_role("combobox", name=rx("description")),
                page.locator("[data-test-id=storyboard-description-field-container] [contenteditable=true]"),
            ],
            "the description box",
        )
        await write(page, about, content.text)
    if content.link:
        link = await find([page.locator("#WebsiteField"), page.get_by_placeholder(rx("link"))], "the link box")
        await write(page, link, content.link)
    submit = await find(
        [page.locator("[data-test-id=storyboard-creation-nav-done] button"), page.get_by_role("button", name=rx("^publish$"))],
        "the Publish button",
    )
    await wait_enabled(submit, "Publish", UPLOAD_TIMEOUT)

    async def confirm() -> str | None:
        return await wait_any(
            [
                saw_link(page.locator("[role=dialog] a[href*='/pin/']"), "https://www.pinterest.com"),
                saw(page.get_by_text(rx("(your pin has been published|you created a pin|pin published)"))),
            ],
            CONFIRM_TIMEOUT,
        )

    return Ready(submit, confirm)


RECIPES: dict[str, Callable[[Page, str | None, Content], Awaitable[Ready]]] = {
    "linkedin": linkedin,
    "facebook": facebook,
    "instagram": instagram,
    "x": x,
    "tiktok": tiktok,
    "pinterest": pinterest,
}
