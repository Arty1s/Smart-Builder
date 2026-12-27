"""What each platform accepts. Shared by the API, the browser and the dashboard."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlparse


@dataclass(frozen=True)
class Platform:
    key: str
    label: str
    login_url: str
    domain: str
    # Signed in once this cookie ("name" or "name=value") exists on ``domain``.
    auth_cookie: str
    max_chars: int
    max_images: int
    media_required: bool = False
    allow_images: bool = True
    allow_video: bool = True
    needs_title: bool = False
    page_hint: str = ""
    login_hint: str = ""


PLATFORMS: dict[str, Platform] = {
    p.key: p
    for p in (
        Platform(
            key="linkedin",
            label="LinkedIn",
            login_url="https://www.linkedin.com/login",
            domain="linkedin.com",
            auth_cookie="li_at",
            max_chars=3000,
            max_images=9,
            page_hint="Company page link, e.g. https://www.linkedin.com/company/12345. Leave empty to post as the person.",
            login_hint="Log in as someone who is an admin of the company page.",
        ),
        Platform(
            key="facebook",
            label="Facebook",
            login_url="https://www.facebook.com/login",
            domain="facebook.com",
            auth_cookie="c_user",
            max_chars=63206,
            max_images=10,
            page_hint="Page link, e.g. https://www.facebook.com/yourpage. Leave empty to post on the profile.",
            login_hint="Log in, open the company page and press Switch so you act as the page. Then save.",
        ),
        Platform(
            key="instagram",
            label="Instagram",
            login_url="https://www.instagram.com/accounts/login/",
            domain="instagram.com",
            auth_cookie="sessionid",
            max_chars=2200,
            max_images=10,
            media_required=True,
            login_hint="Log in with the company account.",
        ),
        Platform(
            key="x",
            label="X",
            login_url="https://x.com/i/flow/login",
            domain="x.com",
            auth_cookie="auth_token",
            max_chars=280,
            max_images=4,
            login_hint="Log in with the company account.",
        ),
        Platform(
            key="tiktok",
            label="TikTok",
            login_url="https://www.tiktok.com/login",
            domain="tiktok.com",
            auth_cookie="sessionid",
            max_chars=2200,
            max_images=0,
            media_required=True,
            allow_images=False,
            login_hint="Log in with the company account.",
        ),
        Platform(
            key="pinterest",
            label="Pinterest",
            login_url="https://www.pinterest.com/login/",
            domain="pinterest.com",
            auth_cookie="_auth=1",
            max_chars=500,
            max_images=1,
            media_required=True,
            needs_title=True,
            login_hint="Log in with the company account and make sure it has at least one board.",
        ),
    )
}


def public_catalog() -> list[dict[str, Any]]:
    hidden = {"auth_cookie", "domain", "login_url"}
    return [{k: v for k, v in asdict(p).items() if k not in hidden} for p in PLATFORMS.values()]


def on_domain(url: str, domain: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == domain or host.endswith("." + domain)


def clean_page_url(platform: Platform, url: str | None) -> str | None:
    """Accept only an https link on the platform's own domain."""
    url = (url or "").strip()
    if not url:
        return None
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.username or not on_domain(url, platform.domain):
        raise ValueError(f"The page link must be an https link on {platform.domain}")
    return f"https://{parsed.netloc}{parsed.path}".rstrip("/") + (f"?{parsed.query}" if parsed.query else "")


def check_content(platform: Platform, body: str, title: str | None, media: list[dict]) -> list[str]:
    """Reasons this content can't go to this platform; empty when it can."""
    problems: list[str] = []
    images = [m for m in media if m.get("kind") == "image"]
    videos = [m for m in media if m.get("kind") == "video"]
    if not body.strip() and not media:
        problems.append("needs some text or media")
    if len(body) > platform.max_chars:
        problems.append(f"text is {len(body) - platform.max_chars} characters over the {platform.max_chars} limit")
    if videos and images:
        problems.append("use either images or one video, not both")
    if len(videos) > 1:
        problems.append("only one video per post")
    if platform.media_required and not media:
        problems.append("needs a video" if not platform.allow_images else "needs an image or video")
    if images and not platform.allow_images:
        problems.append("only takes video")
    elif len(images) > platform.max_images:
        problems.append(f"takes at most {platform.max_images} image{'s' if platform.max_images != 1 else ''}")
    if platform.needs_title and not (title or "").strip():
        problems.append("needs a title")
    return problems
