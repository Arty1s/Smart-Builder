"""Public versioned API (``/api/v1``).

Authentication is *only* ``X-API-Key`` with a live ``sk_live_<32>`` secret.
Cookies and Bearer tokens are ignored here; session-authenticated key
management lives in ``/keys``. Every route is org-scoped from the key itself:
a client cannot choose, guess or spoof an organization. Admin/worker routes
are deliberately absent from this router.

Scopes: ``read`` for reads/list/SSE/artifacts, ``execute`` for create/cancel.
Rate limiting reuses the shared limiter keyed by the key prefix.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.api.executions import (
    _enforce_entitlement,
    _enum_or_str,
    _enqueue_execution,
    _get_entitlement,
)
from app.core.audit_hook import audit_event
from app.core.deps import check_rate_limit, get_db
from app.db import SessionLocal
from app.models import Artifact, Execution, ExecutionEvent, ExecutionMode, ExecutionStatus
from app.schemas.auth import V1ExecutionCreate
from app.schemas.execution import CancelResponse, ExecutionRead
from app.services import api_keys as key_service

router = APIRouter(prefix="/api/v1", tags=["external-api"])
logger = logging.getLogger("app.api.v1")

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


# ---------------------------------------------------------------------------
# Authentication / scopes
# ---------------------------------------------------------------------------
def get_api_key(request: Request, db: Session = Depends(get_db)) -> key_service.ApiKeyRecord:
    """Resolve and rate-limit an API key from X-API-Key only."""
    raw = request.headers.get("X-API-Key")
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-API-Key header required",
        )
    record = key_service.verify_key(db, raw)
    if record is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API key")
    # Per-key (display prefix) sliding-window limit via the shared limiter.
    check_rate_limit(f"apikey:{record.key_prefix}")
    key_service.touch_last_used(db, record.id)
    return record


def require_scope(scope: str):
    """Dependency factory enforcing one API-key scope."""

    def dep(record: key_service.ApiKeyRecord = Depends(get_api_key)) -> key_service.ApiKeyRecord:
        if not key_service.has_scope(record, scope):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"API key is missing the '{scope}' scope",
            )
        return record

    return dep


class _KeyUser:
    """Minimal session-like identity for reusing internal lifecycle helpers."""

    def __init__(self, record: key_service.ApiKeyRecord):
        self.id = record.user_id
        self.organization_id = record.organization_id
        self.is_active = True
        self.is_admin = False


# ---------------------------------------------------------------------------
# Serialization / tenant guards
# ---------------------------------------------------------------------------
def _status(value: Any) -> str:
    return str(getattr(value, "value", value))


def _execution_read(execution: Execution, rationale: str | None = None) -> ExecutionRead:
    return ExecutionRead(
        id=execution.id,
        status=_status(execution.status),
        mode=_status(execution.mode),
        profile=_status(execution.profile),
        prompt=execution.prompt,
        budget=float(execution.budget) if execution.budget is not None else None,
        total_cost=float(execution.total_cost) if execution.total_cost is not None else None,
        error=execution.error,
        routing_explanation=rationale
        or f"Mode {_status(execution.mode)} with profile {_status(execution.profile)}; routing pending.",
        project_id=execution.project_id,
        conversation_id=execution.conversation_id,
        organization_id=execution.organization_id,
        user_id=execution.user_id,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
    )


def _org_execution(db: Session, record: key_service.ApiKeyRecord, execution_id: int) -> Execution:
    """Direct-ID access scoped strictly to the key's organization."""
    execution = db.get(Execution, execution_id)
    if execution is None or int(execution.organization_id or -1) != int(record.organization_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found")
    return execution


def _org_artifact(db: Session, record: key_service.ApiKeyRecord, artifact_id: int) -> Artifact:
    artifact = db.get(Artifact, artifact_id)
    if artifact is None or artifact.execution_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")
    execution = db.get(Execution, artifact.execution_id)
    if execution is None or int(execution.organization_id or -1) != int(record.organization_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")
    return artifact


def _artifact_json(artifact: Artifact) -> dict[str, Any]:
    extra = artifact.extra or {}
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except ValueError:
            extra = {}
    return {
        "id": artifact.id,
        "execution_id": artifact.execution_id,
        "task_id": artifact.task_id,
        "name": artifact.name,
        "kind": artifact.kind,
        "uri": artifact.uri,
        "content_type": artifact.content_type,
        "size_bytes": artifact.size_bytes,
        "has_content": isinstance(extra, dict) and extra.get("content") is not None,
        "created_at": artifact.created_at.isoformat() if artifact.created_at else None,
    }


# ---------------------------------------------------------------------------
# Executions
# ---------------------------------------------------------------------------
@router.post(
    "/executions",
    response_model=ExecutionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_execution(
    payload: V1ExecutionCreate,
    record: key_service.ApiKeyRecord = Depends(require_scope("execute")),
    db: Session = Depends(get_db),
):
    """Create an execution. The organization is taken from the API key only."""
    mode = _enum_or_str(ExecutionMode, payload.mode)
    key_user = _KeyUser(record)
    try:
        entitlement = _get_entitlement(db, key_user)
        tier = getattr(entitlement, "tier", None) or "BASIC"
        _enforce_entitlement(tier, mode)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("external entitlement check unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="Entitlement service unavailable")

    execution = Execution(
        organization_id=record.organization_id,
        user_id=record.user_id,
        status=ExecutionStatus.CREATED,
        mode=mode,
        prompt=payload.prompt,
        budget=payload.budget,
    )
    db.add(execution)
    db.commit()
    db.refresh(execution)

    response = _execution_read(execution)
    try:
        response.routing_explanation = _enqueue_execution(
            db, execution, strategy=payload.strategy
        )
    except Exception as exc:
        # Lifecycle bookkeeping must never fail a valid creation.
        logger.warning("external enqueue failed for execution %s: %s", execution.id, exc)
        db.rollback()
        execution.status = ExecutionStatus.QUEUED
        execution.job_token = uuid.uuid4().hex
        db.commit()
    audit_event(
        db,
        "api.execution.create",
        user_id=record.user_id,
        organization_id=record.organization_id,
        resource_type="execution",
        resource_id=str(execution.id),
        details={"mode": _status(execution.mode), "key_prefix": record.key_prefix},
    )
    return _execution_read(db.get(Execution, execution.id), response.routing_explanation)


@router.get("/executions")
def list_executions(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    record: key_service.ApiKeyRecord = Depends(require_scope("read")),
    db: Session = Depends(get_db),
):
    """List executions of the key's organization only."""
    total = (
        db.query(func.count(Execution.id))
        .filter(Execution.organization_id == record.organization_id)
        .scalar()
        or 0
    )
    rows = (
        db.query(Execution)
        .filter(Execution.organization_id == record.organization_id)
        .order_by(Execution.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "items": [_execution_read(row) for row in rows],
        "limit": limit,
        "offset": offset,
        "total": int(total),
    }


@router.get("/executions/{execution_id}")
def get_execution(
    execution_id: int,
    record: key_service.ApiKeyRecord = Depends(require_scope("read")),
    db: Session = Depends(get_db),
):
    return _execution_read(_org_execution(db, record, execution_id))


@router.post("/executions/{execution_id}/cancel", response_model=CancelResponse)
def cancel_execution(
    execution_id: int,
    record: key_service.ApiKeyRecord = Depends(require_scope("execute")),
    db: Session = Depends(get_db),
):
    execution = _org_execution(db, record, execution_id)
    current = _status(execution.status).upper()
    if current in TERMINAL:
        return CancelResponse(id=execution.id, status=current, cancelled=False)
    execution.status = ExecutionStatus.CANCELLED
    if not execution.error:
        execution.error = "Cancelled via external API"
    seq = (
        db.query(func.max(ExecutionEvent.sequence))
        .filter(ExecutionEvent.execution_id == execution.id)
        .scalar()
        or 0
    ) + 1
    db.add(
        ExecutionEvent(
            execution_id=execution.id,
            event_type="cancelled",
            payload={"by": "api_key", "key_prefix": record.key_prefix},
            sequence=seq,
        )
    )
    db.commit()
    audit_event(
        db,
        "api.execution.cancel",
        user_id=record.user_id,
        organization_id=record.organization_id,
        resource_type="execution",
        resource_id=str(execution.id),
    )
    return CancelResponse(id=execution.id, status="CANCELLED", cancelled=True)


@router.get("/executions/{execution_id}/events")
async def stream_events(
    execution_id: int,
    poll_interval_ms: int = Query(500, ge=50, le=5000),
    max_idle: int = Query(300, ge=1, le=600),
    record: key_service.ApiKeyRecord = Depends(require_scope("read")),
    db: Session = Depends(get_db),
):
    """SSE: replay stored execution events, then live-tail by polling."""
    _org_execution(db, record, execution_id)

    async def generator():
        last_seq = 0
        idle = 0
        yield {"event": "connected", "data": json.dumps({"execution_id": execution_id})}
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
                batch_size = len(events)
                for event in events:
                    last_seq = event.sequence
                    yield {
                        "event": event.event_type,
                        "data": json.dumps(
                            {
                                "id": event.id,
                                "execution_id": event.execution_id,
                                "event_type": event.event_type,
                                "payload": event.payload or {},
                                "sequence": event.sequence,
                            }
                        ),
                    }
                execution = poll_db.get(Execution, execution_id)
                state = _status(execution.status).upper() if execution else "UNKNOWN"
            if state in TERMINAL:
                yield {"event": "done", "data": json.dumps({"status": state})}
                break
            idle = 0 if batch_size else idle + 1
            if batch_size == 0 and idle > 0 and (idle * poll_interval_ms) % 15000 < poll_interval_ms:
                yield {"comment": "heartbeat"}
            if idle > max_idle:
                yield {"event": "done", "data": json.dumps({"status": "TIMEOUT"})}
                break
            await asyncio.sleep(poll_interval_ms / 1000.0)

    return EventSourceResponse(generator())


@router.get("/executions/{execution_id}/artifacts")
def list_execution_artifacts(
    execution_id: int,
    record: key_service.ApiKeyRecord = Depends(require_scope("read")),
    db: Session = Depends(get_db),
):
    _org_execution(db, record, execution_id)
    rows = (
        db.query(Artifact)
        .filter(Artifact.execution_id == execution_id)
        .order_by(Artifact.id.asc())
        .all()
    )
    return [_artifact_json(row) for row in rows]


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(
    artifact_id: int,
    record: key_service.ApiKeyRecord = Depends(require_scope("read")),
    db: Session = Depends(get_db),
):
    """Download artifact bytes with an opaque, sanitized filename."""
    artifact = _org_artifact(db, record, artifact_id)
    extra = artifact.extra if isinstance(artifact.extra, dict) else {}
    content = extra.get("content")
    if content is None:
        raise HTTPException(status_code=404, detail="Artifact content not available")

    from app.api.artifacts import _decode_content

    raw, text = _decode_content(extra, artifact.content_type)
    body = raw if raw is not None else str(text).encode("utf-8")
    return Response(
        content=body,
        media_type=artifact.content_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="artifact-{artifact.id}"'},
    )
