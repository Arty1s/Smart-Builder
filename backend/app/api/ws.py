"""WebSocket endpoint for execution event streaming.

``GET /api/v1/executions/{execution_id}/events/ws``

Authentication (one of):
  * ``?api_key=sk_live_...`` query parameter, or
  * ``Sec-WebSocket-Protocol`` request header carrying a token.

Org-scoped: an execution that does not exist or belongs to another
organization yields close code 4404.  Auth failures yield 4401.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Optional, Set, Tuple

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query, status
from sqlalchemy.orm import Session

from app.api._tenant import get_execution as get_tenant_execution
from app.core.config import settings
from app.core.deps import get_db
from app.core.security import decode_access_token
from app.db import SessionLocal
from app.models import Execution, ExecutionEvent, ExecutionStatus, User
from app.services import api_keys as key_service

logger = logging.getLogger("app.api.ws")

router = APIRouter(prefix="/api/v1", tags=["websocket"])

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}

# (identity, execution_id) -> connection marker
_ACTIVE: Set[Tuple[str, int]] = set()
_ACTIVE_LOCK = asyncio.Lock()


def _identity_from_api_key(record) -> str:
    return f"key:{record.id}"


def _status_value(ex) -> str:
    if ex is None:
        return "UNKNOWN"
    return str(getattr(ex.status, "value", ex.status)).upper()


async def _authenticate(websocket: WebSocket, api_key: Optional[str]) -> Optional[Tuple[str, Any]]:
    """Return (identity, org_id or user) or None on failure (caller closes 4401)."""
    raw = api_key
    if not raw:
        proto = websocket.headers.get("sec-websocket-protocol")
        if proto:
            # Accept either a bare token or a comma-separated list.
            raw = proto.split(",")[0].strip()
    if not raw:
        return None

    db: Session = SessionLocal()
    try:
        if raw.startswith("sk_live_"):
            record = key_service.verify_key(db, raw)
            if record is None:
                return None
            return (_identity_from_api_key(record), ("key", record))
        # Otherwise treat as a JWT access token.
        try:
            payload = decode_access_token(raw)
            uid = int(payload.get("sub"))
        except Exception:
            return None
        user = db.get(User, uid)
        if user is None or not getattr(user, "is_active", True):
            return None
        return (f"user:{uid}", ("user", user))
    finally:
        db.close()


@router.websocket("/executions/{execution_id}/events/ws")
async def execution_events_ws(
    websocket: WebSocket,
    execution_id: int,
    api_key: Optional[str] = Query(default=None),
):
    # Authenticate before accepting.
    auth = await _authenticate(websocket, api_key)
    if auth is None:
        await websocket.accept()
        await websocket.close(code=4401)
        return

    identity, kind_record = auth
    conn_key = (identity, int(execution_id))

    # Connection limit: 1 per identity per execution.
    async with _ACTIVE_LOCK:
        if conn_key in _ACTIVE:
            await websocket.accept()
            await websocket.close(code=4429)
            return
        _ACTIVE.add(conn_key)

    accepted = False
    try:
        await websocket.accept()
        accepted = True

        db = SessionLocal()
        try:
            # Org-scoped execution lookup.
            if kind_record[0] == "key":
                record = kind_record[1]
                execution = db.get(Execution, execution_id)
                if execution is None or int(getattr(execution, "organization_id", -1) or -1) != int(record.organization_id):
                    await websocket.close(code=4404)
                    return
            else:
                user = kind_record[1]
                try:
                    get_tenant_execution(db, execution_id, user)
                except Exception:
                    await websocket.close(code=4404)
                    return
        finally:
            db.close()

        last_seq = 0
        last_heartbeat = time.monotonic()
        # Stream stored events then poll.
        while True:
            with SessionLocal() as poll_db:
                events = (
                    poll_db.query(ExecutionEvent)
                    .filter(
                        ExecutionEvent.execution_id == execution_id,
                        ExecutionEvent.sequence > last_seq,
                    )
                    .order_by(ExecutionEvent.sequence.asc())
                    .all()
                )
                for ev in events:
                    last_seq = ev.sequence
                    payload = ev.payload or {}
                    await websocket.send_json(
                        {
                            "type": "event",
                            "id": ev.id,
                            "execution_id": ev.execution_id,
                            "event_type": ev.event_type,
                            "payload": payload,
                            "sequence": ev.sequence,
                        }
                    )
                ex = poll_db.get(Execution, execution_id)
                state = _status_value(ex)

            if state in TERMINAL:
                await websocket.close(code=1000)
                break

            now = time.monotonic()
            if now - last_heartbeat >= 15.0:
                await websocket.send_json({"type": "ping"})
                last_heartbeat = now

            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.debug("ws error: %s", exc)
    finally:
        async with _ACTIVE_LOCK:
            _ACTIVE.discard(conn_key)
        if accepted:
            try:
                await websocket.close()
            except Exception:
                pass


# Aliases for potential coordinator wiring.
ws_router = router
websocket_router = router

# Best-effort self-registration so the endpoint is available even if the
# application factory has not explicitly included this router yet.
try:
    from app.main import app as _app

    _path = "/api/v1/executions/{execution_id}/events/ws"
    if not any(getattr(r, "path", None) == _path for r in getattr(_app, "routes", [])):
        _app.include_router(router)
except Exception:
    pass
