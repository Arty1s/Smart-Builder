"""Patch notes: what shipped, read from the repository's merged pull requests."""
from __future__ import annotations

import os
import re
from datetime import datetime

import httpx
from sqlalchemy.orm import Session

from app.models import ShippedUpdate

DEFAULT_REPO = "arty1s/smart-builder"
MAX_DETAILS = 2000


class SyncError(Exception):
    pass


def _details(body: str | None) -> str:
    """The description without comments, the byline and the attribution at the end."""
    text = re.sub(r"<!--.*?-->", "", body or "", flags=re.DOTALL)
    keep = [
        line for line in text.splitlines()
        if not re.match(r"\s*(_Requested by|🤖|https://claude\.ai/\S+\s*$|---\s*$)", line)
    ]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()[:MAX_DETAILS]


def fetch_merged() -> list[dict]:
    repo = os.getenv("UPDATES_REPO", "").strip() or DEFAULT_REPO
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "skept-updates"}
    token = os.getenv("UPDATES_GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        r = httpx.get(
            f"https://api.github.com/repos/{repo}/pulls",
            params={"state": "closed", "base": "main", "sort": "updated", "direction": "desc", "per_page": 100},
            headers=headers, timeout=15, follow_redirects=True,
        )
        r.raise_for_status()
        return [p for p in r.json() if p.get("merged_at")]
    except (httpx.HTTPError, ValueError) as exc:
        raise SyncError("GitHub did not answer. Try again in a few minutes.") from exc


def sync(db: Session) -> int:
    """Store merged changes we don't have yet. Returns how many are new."""
    known = {u.number: u for u in db.query(ShippedUpdate)}
    new = 0
    for p in fetch_merged():
        row = known.get(p["number"])
        if row is None:
            row = ShippedUpdate(number=p["number"])
            db.add(row)
            new += 1
        row.title = p["title"][:300]
        row.details = _details(p.get("body"))
        row.shipped_at = datetime.fromisoformat(p["merged_at"].replace("Z", "+00:00"))
    db.commit()
    return new
