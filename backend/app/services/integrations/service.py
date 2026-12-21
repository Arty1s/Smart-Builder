"""Database-facing integration service: CRUD, tool calls, webhooks, replies."""
from __future__ import annotations

import copy
import json
import logging
import secrets as _secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.security import decrypt_secret, encrypt_secret
from app.models import (
    Conversation,
    Execution,
    ExecutionEvent,
    IntegrationConnection,
    IntegrationEvent,
    Message,
    User,
)

from .base import ConnectionContext, IntegrationError
from .registry import CONNECTORS, PLANNED, get_connector

logger = logging.getLogger("app.integrations")

TERMINAL = ("COMPLETED", "FAILED", "CANCELLED")
REPLY_TIMEOUT = timedelta(hours=2)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _status_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


# ---------------------------------------------------------------------------
# Secrets / context
# ---------------------------------------------------------------------------


def _load_secrets(conn: IntegrationConnection) -> dict:
    if not conn.encrypted_secret:
        return {}
    try:
        data = json.loads(decrypt_secret(conn.encrypted_secret))
        return data if isinstance(data, dict) else {}
    except Exception:
        logger.warning("could not decrypt secrets for integration %s", conn.id)
        return {}


def _context(conn: IntegrationConnection) -> ConnectionContext:
    return ConnectionContext(
        connection_id=conn.id,
        organization_id=conn.organization_id,
        user_id=conn.user_id,
        name=conn.name,
        config=copy.deepcopy(conn.config or {}),
        secrets=_load_secrets(conn),
        webhook_id=conn.webhook_id,
    )


def _persist(conn: IntegrationConnection, ctx: ConnectionContext, *, force: bool = False) -> None:
    if ctx.config_changed or force:
        conn.config = copy.deepcopy(ctx.config)
        flag_modified(conn, "config")
    if ctx.secrets_changed or force:
        conn.encrypted_secret = encrypt_secret(json.dumps(ctx.secrets)) if ctx.secrets else None
    ctx.config_changed = ctx.secrets_changed = False


def public_view(conn: IntegrationConnection) -> dict:
    connector = CONNECTORS.get(conn.kind)
    config = dict(conn.config or {})
    if connector is not None:
        config = connector.public_config(config)
    tools_preview = None
    if conn.kind == "mcp":
        tools_preview = len(config.pop("tools", []) or [])
    if conn.kind == "custom_api":
        config["endpoints"] = len(config.get("endpoints") or [])
    secret_names = sorted(_load_secrets(conn).keys())
    view = {
        "id": conn.id,
        "kind": conn.kind,
        "name": conn.name,
        "status": conn.status,
        "status_detail": conn.status_detail,
        "config": config,
        # Only which secrets are set, never their values.
        "secrets_set": [s for s in secret_names if s != "webhook_secret"],
        "created_at": conn.created_at.isoformat() if conn.created_at else None,
        "last_used_at": conn.last_used_at.isoformat() if conn.last_used_at else None,
    }
    if tools_preview is not None:
        view["tool_count"] = tools_preview
    return view


def catalog() -> list[dict]:
    items = [c.catalog_entry() for c in CONNECTORS.values()]
    items += [dict(p, available=False, fields=[]) for p in PLANNED]
    return items


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


def _run_setup(conn: IntegrationConnection, ctx: ConnectionContext) -> None:
    connector = get_connector(conn.kind)
    try:
        result = connector.setup(ctx)
        conn.status = result.status
        conn.status_detail = result.detail
    except IntegrationError as exc:
        conn.status = exc.status if exc.status != "error" else "error"
        conn.status_detail = str(exc)
    _persist(conn, ctx, force=True)


def create_connection(db: Session, *, organization_id: int, user_id: int, kind: str,
                      name: str | None, data: dict) -> IntegrationConnection:
    connector = get_connector(kind)
    config, secrets = connector.split_input(dict(data or {}))
    for spec in connector.fields:  # apply defaults
        if not spec.get("secret") and spec["name"] not in config and "default" in spec:
            config[spec["name"]] = spec["default"]
    connector.validate(config, secrets, creating=True)
    conn = IntegrationConnection(
        organization_id=organization_id,
        user_id=user_id,
        kind=kind,
        name=(name or connector.label)[:255],
        status="pending",
        config=copy.deepcopy(config),
        webhook_id=_secrets.token_urlsafe(24),
    )
    db.add(conn)
    db.flush()
    ctx = ConnectionContext(
        connection_id=conn.id, organization_id=organization_id, user_id=user_id,
        name=conn.name, config=config, secrets=secrets, webhook_id=conn.webhook_id,
    )
    _run_setup(conn, ctx)
    db.commit()
    db.refresh(conn)
    return conn


def get_connection(db: Session, connection_id: int, *, organization_id: int, user_id: int) -> IntegrationConnection | None:
    return (
        db.query(IntegrationConnection)
        .filter(
            IntegrationConnection.id == connection_id,
            IntegrationConnection.organization_id == organization_id,
            IntegrationConnection.user_id == user_id,
        )
        .first()
    )


def list_connections(db: Session, *, organization_id: int, user_id: int) -> list[IntegrationConnection]:
    return (
        db.query(IntegrationConnection)
        .filter(
            IntegrationConnection.organization_id == organization_id,
            IntegrationConnection.user_id == user_id,
        )
        .order_by(IntegrationConnection.id.asc())
        .all()
    )


def update_connection(db: Session, conn: IntegrationConnection, *, name: str | None, data: dict) -> IntegrationConnection:
    connector = get_connector(conn.kind)
    config_in, secrets_in = connector.split_input(dict(data or {}))
    ctx = _context(conn)
    merged_config = dict(ctx.config)
    merged_config.update(config_in)
    merged_secrets = dict(ctx.secrets)
    merged_secrets.update(secrets_in)
    connector.validate(merged_config, merged_secrets, creating=False)
    ctx.config, ctx.secrets = merged_config, merged_secrets
    if name:
        conn.name = name[:255]
    _run_setup(conn, ctx)
    db.commit()
    db.refresh(conn)
    return conn


def reconnect(db: Session, conn: IntegrationConnection) -> IntegrationConnection:
    ctx = _context(conn)
    _run_setup(conn, ctx)
    db.commit()
    db.refresh(conn)
    return conn


def delete_connection(db: Session, conn: IntegrationConnection) -> None:
    try:
        get_connector(conn.kind).teardown(_context(conn))
    except Exception:
        logger.info("teardown failed for integration %s", conn.id)
    db.delete(conn)
    db.commit()


def test_connection(db: Session, conn: IntegrationConnection) -> dict:
    ctx = _context(conn)
    try:
        result = get_connector(conn.kind).test(ctx)
        if result.get("ok") and conn.status in ("error", "needs_auth"):
            conn.status, conn.status_detail = "active", None
    except IntegrationError as exc:
        result = {"ok": False, "error": str(exc)}
        conn.status, conn.status_detail = exc.status, str(exc)
    _persist(conn, ctx)
    db.commit()
    return result


def list_tools(conn: IntegrationConnection) -> list[dict]:
    return [t.to_dict() for t in get_connector(conn.kind).list_tools(_context(conn))]


def call_tool(db: Session, conn: IntegrationConnection, name: str, args: dict) -> Any:
    if conn.status not in ("active", "needs_public_url"):
        raise IntegrationError(f"This connection isn't ready ({conn.status}). Fix it in Settings first.")
    ctx = _context(conn)
    result = get_connector(conn.kind).call_tool(ctx, name, dict(args or {}))
    conn.last_used_at = _now()
    _persist(conn, ctx)
    db.add(IntegrationEvent(
        connection_id=conn.id, direction="outbound", event_type="tool_call",
        status="done", payload={"tool": name},
    ))
    db.commit()
    return result


def tools_for_user(db: Session, *, organization_id: int, user_id: int) -> list[dict]:
    """Every tool from the user's ready connections, named ``<kind>_<id>__<tool>``.

    This is the hook the agent runtime uses to offer integration tools.
    """
    out: list[dict] = []
    for conn in list_connections(db, organization_id=organization_id, user_id=user_id):
        if conn.status not in ("active", "needs_public_url"):
            continue
        for tool in list_tools(conn):
            tool = dict(tool)
            tool["name"] = f"{conn.kind}_{conn.id}__{tool['name']}"
            tool["connection_id"] = conn.id
            tool["connection_name"] = conn.name
            out.append(tool)
    return out


# ---------------------------------------------------------------------------
# Inbound webhooks
# ---------------------------------------------------------------------------


def handle_webhook(db: Session, kind: str, webhook_id: str, headers: dict, body: Any) -> tuple[int, dict]:
    conn = (
        db.query(IntegrationConnection)
        .filter(IntegrationConnection.webhook_id == webhook_id, IntegrationConnection.kind == kind)
        .first()
    )
    if conn is None:
        return 404, {"ok": False}
    connector = get_connector(conn.kind)
    ctx = _context(conn)
    result = connector.handle_webhook(ctx, headers, body)
    if result.status_code >= 400:
        return result.status_code, result.body
    _persist(conn, ctx)
    for action in result.actions:
        try:
            _apply_action(db, conn, ctx, action)
        except Exception as exc:  # one bad action must not 500 the webhook
            logger.warning("integration %s action %s failed: %s", conn.id, action.get("type"), exc)
    _persist(conn, ctx)
    db.commit()
    return result.status_code, result.body


def _apply_action(db: Session, conn: IntegrationConnection, ctx: ConnectionContext, action: dict) -> None:
    connector = get_connector(conn.kind)
    kind = action.get("type")
    if kind == "reply":
        connector.send_text(ctx, action["chat_id"], action["text"])  # type: ignore[attr-defined]
        return
    if kind == "run_prompt":
        _run_prompt(db, conn, ctx, action)


def _chat_conversation(db: Session, conn: IntegrationConnection, ctx: ConnectionContext, chat_id: str) -> int | None:
    chats = list(ctx.config.get("allowed_chats") or [])
    for entry in chats:
        if str(entry.get("id")) != chat_id:
            continue
        conv_id = entry.get("conversation_id")
        if conv_id and db.get(Conversation, conv_id) is not None:
            return int(conv_id)
        conv = Conversation(
            organization_id=conn.organization_id,
            user_id=conn.user_id,
            title=f"{conn.name}: {entry.get('title') or chat_id}"[:255],
            context={"source": conn.kind, "integration_id": conn.id, "chat_id": chat_id},
        )
        db.add(conv)
        db.flush()
        entry["conversation_id"] = conv.id
        ctx.update_config(allowed_chats=chats)
        return conv.id
    return None


def _run_prompt(db: Session, conn: IntegrationConnection, ctx: ConnectionContext, action: dict) -> None:
    from fastapi import HTTPException

    from app.api.executions import create_execution
    from app.schemas.execution import ExecutionCreate

    connector = get_connector(conn.kind)
    chat_id = str(action["chat_id"])
    owner = db.get(User, conn.user_id)
    if owner is None or not getattr(owner, "is_active", True):
        connector.send_text(ctx, chat_id, "This bot's owner account is not active.")  # type: ignore[attr-defined]
        return
    conversation_id = _chat_conversation(db, conn, ctx, chat_id)
    text = str(action.get("text") or "")[:20000]
    try:
        execution = create_execution(
            ExecutionCreate(
                prompt=text,
                conversation_id=conversation_id,
                metadata={"source": conn.kind, "integration_id": conn.id},
            ),
            user=owner,
            db=db,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else "request was rejected"
        connector.send_text(ctx, chat_id, f"Couldn't start that: {detail}")  # type: ignore[attr-defined]
        return
    exec_id = getattr(execution, "id", None)
    if conversation_id:
        db.add(Message(conversation_id=conversation_id, role="user", content=text, execution_id=exec_id))
    db.add(IntegrationEvent(
        connection_id=conn.id, direction="inbound", event_type="message",
        status="waiting", external_ref=chat_id, execution_id=exec_id,
        payload={"message_id": action.get("message_id")},
    ))
    conn.last_used_at = _now()
    try:
        from .telegram import telegram_request

        if conn.kind == "telegram":
            telegram_request(ctx.secrets.get("bot_token") or "", "sendChatAction",
                             {"chat_id": chat_id, "action": "typing"})
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Delivering replies (called from the worker loop)
# ---------------------------------------------------------------------------


def final_output(db: Session, execution_id: int) -> str | None:
    events = (
        db.query(ExecutionEvent)
        .filter(ExecutionEvent.execution_id == execution_id)
        .order_by(ExecutionEvent.sequence.desc())
        .limit(200)
        .all()
    )
    for ev in events:
        payload = ev.payload
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = None
        if isinstance(payload, dict):
            for key in ("output", "content", "result"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    return value
    return None


def deliver_pending_replies(db: Session, *, limit: int = 50) -> int:
    """Send finished execution results back to the chat that asked."""
    pending = (
        db.query(IntegrationEvent)
        .filter(IntegrationEvent.status == "waiting", IntegrationEvent.execution_id.isnot(None))
        .order_by(IntegrationEvent.id.asc())
        .limit(limit)
        .all()
    )
    sent = 0
    for event in pending:
        execution = db.get(Execution, event.execution_id)
        conn = db.get(IntegrationConnection, event.connection_id)
        if conn is None:
            event.status = "dropped"
            continue
        created = event.created_at
        if created is not None and created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        status = _status_value(getattr(execution, "status", "")) if execution else "FAILED"
        if execution is not None and status not in TERMINAL:
            if status == "AWAITING_APPROVAL" and not (event.payload or {}).get("approval_notified"):
                text = "This request needs your approval in Smart-Builder before I can continue."
            elif created is not None and _now() - created > REPLY_TIMEOUT:
                text = "Still working on this after 2 hours. Check Smart-Builder for the result."
                event.status = "expired"
            else:
                continue
            if event.status != "expired":
                event.payload = dict(event.payload or {}, approval_notified=True)
        elif status == "COMPLETED":
            text = final_output(db, event.execution_id) or "Done, but there was no text output. See Smart-Builder."
        elif status == "CANCELLED":
            text = "That request was cancelled."
        else:
            err = getattr(execution, "error", None) if execution else None
            text = "Sorry, that request failed." + (f" ({str(err)[:300]})" if err else "")
        ctx = _context(conn)
        try:
            get_connector(conn.kind).send_text(ctx, str(event.external_ref), text)  # type: ignore[attr-defined]
            if execution is None or (event.status == "waiting" and status in TERMINAL):
                event.status = "delivered"
            sent += 1
            conv_id = None
            for entry in ctx.config.get("allowed_chats") or []:
                if str(entry.get("id")) == str(event.external_ref):
                    conv_id = entry.get("conversation_id")
            if conv_id and status == "COMPLETED":
                db.add(Message(conversation_id=conv_id, role="assistant", content=text,
                               execution_id=event.execution_id))
        except Exception as exc:
            event.status = "failed"
            event.error = str(exc)[:500]
    db.commit()
    return sent
