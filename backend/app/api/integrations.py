"""Integrations (connectors) API.

Dashboard routes need the normal session. The ``/integrations/hooks/...``
routes are called by outside services (Telegram) and authenticate with a random
per-connection URL id plus each platform's own secret/signature check.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api._tenant import primary_org_id
from app.core.audit_hook import audit_event
from app.core.deps import get_current_user, get_db
from app.services.integrations import IntegrationError
from app.services.integrations import service as svc

router = APIRouter(prefix="/integrations", tags=["integrations"])
logger = logging.getLogger("app.api.integrations")


class ConnectionCreate(BaseModel):
    kind: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, max_length=255)
    data: dict[str, Any] = Field(default_factory=dict)


class ConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    data: dict[str, Any] = Field(default_factory=dict)


class ToolCall(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


def _owner(db: Session, user: Any) -> tuple[int, int]:
    org_id = primary_org_id(db, user)
    user_id = getattr(user, "id", None)
    if org_id is None or user_id is None:
        raise HTTPException(status_code=403, detail="Account has no organization")
    return int(org_id), int(user_id)


def _load(db: Session, user: Any, connection_id: int):
    org_id, user_id = _owner(db, user)
    conn = svc.get_connection(db, connection_id, organization_id=org_id, user_id=user_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Integration not found")
    return conn


def _bad(exc: IntegrationError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/catalog")
def get_catalog(user=Depends(get_current_user)):
    return {"integrations": svc.catalog()}


@router.get("")
def list_integrations(user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id, user_id = _owner(db, user)
    return [svc.public_view(c) for c in svc.list_connections(db, organization_id=org_id, user_id=user_id)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_integration(payload: ConnectionCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id, user_id = _owner(db, user)
    try:
        conn = svc.create_connection(
            db, organization_id=org_id, user_id=user_id, kind=payload.kind,
            name=payload.name, data=payload.data,
        )
    except IntegrationError as exc:
        db.rollback()
        raise _bad(exc)
    audit_event(db, "integration.create", user_id=user_id, organization_id=org_id,
                resource_type="integration", resource_id=str(conn.id),
                details={"kind": conn.kind, "status": conn.status})
    return svc.public_view(conn)


@router.get("/{connection_id}")
def get_integration(connection_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    return svc.public_view(_load(db, user, connection_id))


@router.patch("/{connection_id}")
def update_integration(connection_id: int, payload: ConnectionUpdate, user=Depends(get_current_user),
                       db: Session = Depends(get_db)):
    conn = _load(db, user, connection_id)
    try:
        conn = svc.update_connection(db, conn, name=payload.name, data=payload.data)
    except IntegrationError as exc:
        db.rollback()
        raise _bad(exc)
    audit_event(db, "integration.update", user_id=conn.user_id, organization_id=conn.organization_id,
                resource_type="integration", resource_id=str(conn.id), details={"status": conn.status})
    return svc.public_view(conn)


@router.post("/{connection_id}/reconnect")
def reconnect_integration(connection_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conn = svc.reconnect(db, _load(db, user, connection_id))
    return svc.public_view(conn)


@router.delete("/{connection_id}")
def delete_integration(connection_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conn = _load(db, user, connection_id)
    org_id, user_id, kind = conn.organization_id, conn.user_id, conn.kind
    svc.delete_connection(db, conn)
    audit_event(db, "integration.delete", user_id=user_id, organization_id=org_id,
                resource_type="integration", resource_id=str(connection_id), details={"kind": kind})
    return {"status": "ok", "deleted": True}


@router.post("/{connection_id}/test")
def test_integration(connection_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conn = _load(db, user, connection_id)
    result = svc.test_connection(db, conn)
    return {"result": result, "integration": svc.public_view(conn)}


@router.get("/{connection_id}/tools")
def integration_tools(connection_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    conn = _load(db, user, connection_id)
    return {"tools": svc.list_tools(conn)}


@router.post("/{connection_id}/tools/{tool_name}")
def call_integration_tool(connection_id: int, tool_name: str, payload: ToolCall,
                          user=Depends(get_current_user), db: Session = Depends(get_db)):
    conn = _load(db, user, connection_id)
    try:
        result = svc.call_tool(db, conn, tool_name, payload.arguments)
    except IntegrationError as exc:
        db.rollback()
        raise _bad(exc)
    audit_event(db, "integration.tool_call", user_id=conn.user_id, organization_id=conn.organization_id,
                resource_type="integration", resource_id=str(conn.id), details={"tool": tool_name})
    return {"result": result}


# --- Inbound webhooks (no session; verified per platform) ------------------


@router.post("/hooks/{kind}/{webhook_id}", include_in_schema=False)
async def integration_webhook(kind: str, webhook_id: str, request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    if len(raw) > 1_000_000:
        return JSONResponse({"ok": False}, status_code=413)
    try:
        import json

        body = json.loads(raw or b"{}")
    except ValueError:
        return JSONResponse({"ok": False}, status_code=400)
    try:
        code, out = svc.handle_webhook(db, kind, webhook_id, dict(request.headers), body)
    except IntegrationError:
        return JSONResponse({"ok": False}, status_code=404)
    except Exception:
        logger.exception("integration webhook failed")
        db.rollback()
        # 200 so the platform doesn't retry a message we can't process.
        return JSONResponse({"ok": False}, status_code=200)
    return JSONResponse(out, status_code=code)
