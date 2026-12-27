"""In-process queue of account problems seen on real OpenCode calls.

Adapters call :func:`note_response` for every HTTP answer. It only appends to
a bounded queue: no database, no network, and never an exception, so it is safe
on the request path. ``opencode_monitor`` drains the queue and raises alerts.
"""
from __future__ import annotations

from collections import deque
from typing import Any

#: status -> kind, for answers that say something about our account.
ACCOUNT_STATUSES = {401: "auth", 402: "no_credit", 429: "rate_limited"}

_queue: deque[str] = deque(maxlen=500)


def is_opencode_host(host: str | None) -> bool:
    host = (host or "").lower()
    return host == "opencode.ai" or host.endswith(".opencode.ai")


def note_response(response: Any) -> None:
    try:
        kind = ACCOUNT_STATUSES.get(response.status_code)
        if kind and is_opencode_host(response.request.url.host):
            _queue.append(kind)
    except Exception:  # monitoring must never break a model call
        pass


def note_paid_success(base_url: str | None, cost_usd: float | None) -> None:
    """A call that cost money went through, so the balance is not empty."""
    try:
        from urllib.parse import urlsplit

        if cost_usd and cost_usd > 0 and is_opencode_host(urlsplit(base_url or "").hostname):
            _queue.append("paid_ok")
    except Exception:
        pass


def drain() -> list[str]:
    out: list[str] = []
    while True:
        try:
            out.append(_queue.popleft())
        except IndexError:
            return out
