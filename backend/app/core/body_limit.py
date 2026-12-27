"""ASGI request-body size limit (audit finding SEC-005).

Rejects oversized bodies with HTTP 413 *before* FastAPI/Pydantic parses JSON,
so a 5 MiB string cannot be persisted or processed. The limit is configurable
via ``MAX_REQUEST_BYTES`` (default 2 MiB). Multipart upload paths get a larger
``UPLOAD_MAX_REQUEST_BYTES`` budget (default 12 MiB) because thumbnails and
artifact uploads are intentionally binary payloads.

The coordinator wires this into ``main.py`` via ``setup_body_limit(app)``;
this module never imports or modifies ``main.py``.
"""
from __future__ import annotations

import json
import logging
import os
import re

from fastapi import FastAPI

logger = logging.getLogger("app.core.body_limit")

DEFAULT_MAX_REQUEST_BYTES = 2 * 1024 * 1024
DEFAULT_UPLOAD_MAX_REQUEST_BYTES = 12 * 1024 * 1024


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, "") or default)
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default


MAX_REQUEST_BYTES = _env_int("MAX_REQUEST_BYTES", DEFAULT_MAX_REQUEST_BYTES)
UPLOAD_MAX_REQUEST_BYTES = _env_int("UPLOAD_MAX_REQUEST_BYTES", DEFAULT_UPLOAD_MAX_REQUEST_BYTES)

_THUMBNAIL_PATH = re.compile(r"^/projects/[^/]+/thumbnail/?$")


# Social hub media streams to disk and enforces its own, larger cap, so it must
# not be buffered here (videos would sit in memory).
STREAMED_PATHS = frozenset({"/admin/social/media"})


def is_upload_path(path: str) -> bool:
    """Paths allowed the larger multipart budget."""
    normalized = path.rstrip("/") or "/"
    return (
        normalized == "/artifacts"
        or normalized.startswith("/artifacts/")
        or bool(_THUMBNAIL_PATH.match(path))
    )


def limit_for_path(path: str) -> int:
    return UPLOAD_MAX_REQUEST_BYTES if is_upload_path(path) else MAX_REQUEST_BYTES


class BodyLimitMiddleware:
    """Pure-ASGI middleware; no dependency on Starlette's BaseHTTPMiddleware."""

    def __init__(
        self,
        app,
        *,
        max_bytes: int | None = None,
        upload_max_bytes: int | None = None,
    ):
        self.app = app
        self.max_bytes = int(max_bytes or MAX_REQUEST_BYTES)
        self.upload_max_bytes = int(upload_max_bytes or UPLOAD_MAX_REQUEST_BYTES)

    @staticmethod
    async def _reject(send, limit: int) -> None:
        body = json.dumps(
            {"detail": "Request body too large", "max_bytes": limit}
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path in STREAMED_PATHS:
            await self.app(scope, receive, send)
            return
        limit = (
            self.upload_max_bytes if is_upload_path(path) else self.max_bytes
        )
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        declared = headers.get(b"content-length")
        if declared:
            try:
                length = int(declared)
            except (TypeError, ValueError):
                length = 0
            if length > limit:
                logger.warning("rejecting oversized request body: %s bytes > %s for %s", length, limit, path)
                await self._reject(send, limit)
                return

        # Pre-read the streamed body with a hard cap: downstream parsers turn
        # mid-stream aborts into 400/422 responses before we can answer 413
        # (chunked-transfer bypass).  Buffering is bounded by `limit`
        # (default 2 MiB; uploads 12 MiB) — the same order downstream parsing
        # would hold anyway.  Oversized → clean 413 before the app runs.
        buffered: list[dict] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                buffered.append(message)
                break
            body = message.get("body", b"") or b""
            total += len(body)
            if total > limit:
                logger.warning("rejecting streamed request body over %s bytes for %s", limit, path)
                await self._reject(send, limit)
                return
            buffered.append(message)
            if not message.get("more_body", False):
                break

        replay = iter(buffered)

        async def limited_receive():
            try:
                return next(replay)
            except StopIteration:
                return await receive()

        await self.app(scope, limited_receive, send)


def setup_body_limit(app: FastAPI) -> None:
    """Register the size limiter on ``app`` (called by the coordinator)."""
    app.add_middleware(BodyLimitMiddleware)
