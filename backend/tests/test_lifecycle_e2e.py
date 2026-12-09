"""P0 lifecycle end-to-end suite (TestClient + real Worker.run_once on sqlite).

All inference is MockProvider / canned ``chat_fn`` responses. No real provider,
network call or code execution is used. The suite covers all four execution
modes plus cancel, timeout, budget, retry/escalation, idempotency, recovery and
SSE replay/live-tail.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from app.core.deps import reset_rate_limits
from app.db import SessionLocal
from app.models import (
    Artifact,
    Execution,
    ExecutionEvent,
    ExecutionStatus,
    ExecutionTask,
    QuotaReservation,
    RoutingDecision,
    UsageRecord,
)
from app.services.providers.base import ChatRequest
from app.services.providers.mock_provider import MockProvider
from app.workers.runner import ExecutionWorker, WorkerConfig

PROMPT = (
    "Analyze the supplied requirements, implement the deliverable, and then "
    "validate the result with clear acceptance criteria and a short summary."
)


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _create(client, token: str, mode: str, **extra) -> int:
    payload = {"prompt": PROMPT, "mode": mode, "profile": "BALANCED"}
    payload.update(extra)
    response = client.post("/executions", json=payload, headers=_headers(token))
    assert response.status_code == 201, response.text
    # The 201 snapshot remains CREATED for existing clients; the persisted row
    # is already QUEUED (or AWAITING_CLARIFICATION for unusably short prompts).
    assert response.json()["status"] == "CREATED"
    return int(response.json()["id"])


def _ok_chat(task, model_id, messages):
    """Deterministic canned response with explicit usage (MOCK, never real)."""
    text = f"mock deliverable for {getattr(task, 'id', 'task')} by {model_id}"
    return {
        "content": text + " - complete and validated.",
        "usage": {"input_tokens": 12, "output_tokens": 9, "cost_usd": 0.001},
        "is_mock": True,
    }


def _make_worker(chat_fn=None, **config):
    return ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(
            worker_id="e2e-worker",
            provider_timeout_s=1.0,
            max_duration_s=5.0,
            poll_interval_s=0.01,
        ),
        chat_fn=chat_fn,
    )


def _event_types(db, execution_id: int) -> list[str]:
    return [
        row[0]
        for row in db.execute(
            text(
                "SELECT event_type FROM execution_events WHERE execution_id=:id "
                "ORDER BY sequence, id"
            ),
            {"id": execution_id},
        ).all()
    ]


def _status(db, execution_id: int) -> str:
    return str(
        db.execute(
            text("SELECT status FROM executions WHERE id=:id"), {"id": execution_id}
        ).scalar()
    )


# ---------------------------------------------------------------------------
# All four modes to COMPLETED
# ---------------------------------------------------------------------------


@pytest.mark.mock
@pytest.mark.parametrize("mode", ["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"])
def test_mode_reaches_completed(client, admin_token, db_session, mode):
    execution_id = _create(client, admin_token, mode)

    # Synchronous pre-worker lifecycle has run inside POST /executions.
    events = _event_types(db_session, execution_id)
    for name in ("ANALYZING", "ANALYSIS", "PLANNING", "PLAN", "ROUTING", "ROUTE_DECISION", "QUEUED"):
        assert name in events, (name, events)
    analysis = db_session.execute(
        text("SELECT payload FROM execution_events WHERE execution_id=:id AND event_type='ANALYSIS'"),
        {"id": execution_id},
    ).scalar()
    if isinstance(analysis, str):
        analysis = json.loads(analysis)
    assert analysis and analysis.get("task_category")
    assert analysis.get("intent")
    decision = db_session.query(RoutingDecision).filter_by(execution_id=execution_id).one()
    assert decision.rationale
    tasks = db_session.query(ExecutionTask).filter_by(execution_id=execution_id).order_by(ExecutionTask.id).all()
    assert tasks, "task DAG must be persisted before QUEUED"

    worker = _make_worker(_ok_chat)
    assert worker.run_once() == 1
    db_session.expire_all()  # ORM identity map was populated before the worker ran

    detail = client.get(f"/executions/{execution_id}", headers=_headers(admin_token))
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["status"] == "COMPLETED", body
    assert body["total_cost"] and float(body["total_cost"]) > 0
    assert "mock" in (body.get("routing_explanation") or "").lower()

    events = _event_types(db_session, execution_id)
    assert "RUNNING" in events and "VALIDATING" in events and "COMPLETED" in events
    assert any(e.startswith("agent:") for e in events)
    assert events.index("QUEUED") < events.index("RUNNING") < events.index("VALIDATING") < events.index("COMPLETED")

    task_rows = db_session.query(ExecutionTask).filter_by(execution_id=execution_id).all()
    assert task_rows
    assert all(
        str(row.status.value if hasattr(row.status, "value") else row.status) in {"COMPLETED"}
        for row in task_rows
    ), [str(row.status) for row in task_rows]

    usage = db_session.query(UsageRecord).filter_by(execution_id=execution_id).all()
    assert len(usage) == len(task_rows) >= 1
    assert sum(int(r.output_tokens or 0) for r in usage) > 0

    reservations = db_session.query(QuotaReservation).filter_by(execution_id=execution_id).all()
    assert len(reservations) == 1
    assert reservations[0].status == "RECONCILED"

    artifacts = db_session.query(Artifact).filter_by(execution_id=execution_id).all()
    assert len(artifacts) == 1
    assert artifacts[0].name == f"deliverable-{execution_id}.md"
    assert artifacts[0].extra and "mock deliverable" in str(artifacts[0].extra)


# ---------------------------------------------------------------------------
# Cancel mid-run
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_cancel_mid_run(client, admin_token, db_session):
    execution_id = _create(client, admin_token, "SAME_MODEL_MULTI")

    calls = {"n": 0}

    async def cancelling_chat(task, model_id, messages):
        calls["n"] += 1
        if calls["n"] == 2:
            # Cancel from inside the run: the worker must observe the flag
            # before starting the next task and finish as CANCELLED.
            with SessionLocal() as db:
                db.execute(
                    text("UPDATE executions SET status='CANCELLED', error='Cancelled by user' WHERE id=:id"),
                    {"id": execution_id},
                )
                db.commit()
        await asyncio.sleep(0)
        return _ok_chat(task, model_id, messages)

    worker = _make_worker(cancelling_chat)
    assert worker.run_once() == 1

    assert _status(db_session, execution_id) == "CANCELLED"
    assert "CANCELLED" in _event_types(db_session, execution_id)
    assert db_session.query(Artifact).filter_by(execution_id=execution_id).count() == 0
    reservation = db_session.query(QuotaReservation).filter_by(execution_id=execution_id).one()
    assert reservation.status == "RELEASED"


# ---------------------------------------------------------------------------
# Provider timeout (MockProvider latency knob) -> FAILED, never hangs
# ---------------------------------------------------------------------------


class SlowMockProvider(MockProvider):
    """MockProvider whose latency_ms actually delays the chat response."""

    async def chat(self, request: ChatRequest):
        await asyncio.sleep(self._latency_ms / 1000.0)
        return await super().chat(request)


@pytest.mark.mock
def test_provider_timeout_fails_without_hang(client, admin_token, db_session):
    execution_id = _create(client, admin_token, "SINGLE")
    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(
            worker_id="timeout-worker",
            provider_timeout_s=0.02,
            max_duration_s=2.0,
        ),
        provider=SlowMockProvider(latency_ms=300),
    )
    started = time.monotonic()
    assert worker.run_once() == 1
    assert time.monotonic() - started < 2.0

    assert _status(db_session, execution_id) == "FAILED"
    failure = client.get(f"/executions/{execution_id}", headers=_headers(admin_token)).json()
    assert "Timeout" in (failure.get("error") or ""), failure
    assert "EXECUTION_ERROR" in _event_types(db_session, execution_id)
    assert db_session.query(Artifact).filter_by(execution_id=execution_id).count() == 0


# ---------------------------------------------------------------------------
# Budget exhaustion mid-run
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_budget_exhaustion_mid_run(client, admin_token, db_session):
    execution_id = _create(client, admin_token, "SINGLE", budget=0.01)

    def expensive_chat(task, model_id, messages):
        return {
            "content": "mock deliverable that would exceed the tiny budget",
            "usage": {"input_tokens": 10, "output_tokens": 10, "cost_usd": 1.0},
            "is_mock": True,
        }

    assert _make_worker(expensive_chat).run_once() == 1

    assert _status(db_session, execution_id) == "FAILED"
    failure = client.get(f"/executions/{execution_id}", headers=_headers(admin_token)).json()
    error = (failure.get("error") or "").lower()
    assert "cost" in error and ("budget" in error or "0.01" in error), failure
    assert db_session.query(Artifact).filter_by(execution_id=execution_id).count() == 0


# ---------------------------------------------------------------------------
# Partial agent failure: retry then success / escalation then fail
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_partial_agent_failure_retries_then_completes(client, admin_token, db_session):
    execution_id = _create(client, admin_token, "SAME_MODEL_MULTI")
    attempts: dict[str, int] = {}

    async def flaky_chat(task, model_id, messages):
        task_id = str(getattr(task, "id", "?"))
        attempts[task_id] = attempts.get(task_id, 0) + 1
        if task_id == "t2" and attempts[task_id] == 1:
            raise RuntimeError("transient mock provider failure")
        await asyncio.sleep(0)
        return _ok_chat(task, model_id, messages)

    assert _make_worker(flaky_chat).run_once() == 1
    assert _status(db_session, execution_id) == "COMPLETED"
    assert attempts.get("t2") == 2
    events = _event_types(db_session, execution_id)
    assert "agent:task_error" in events
    assert "agent:agent_state" in events


@pytest.mark.mock
def test_partial_agent_failure_escalates_then_fails(client, admin_token, db_session):
    execution_id = _create(client, admin_token, "MULTI_MODEL_MULTI")

    def always_fails(task, model_id, messages):
        raise RuntimeError("permanent mock provider failure")

    assert _make_worker(always_fails).run_once() == 1
    assert _status(db_session, execution_id) == "FAILED"
    events = _event_types(db_session, execution_id)
    assert "agent:task_error" in events
    detail = client.get(f"/executions/{execution_id}", headers=_headers(admin_token)).json()
    assert "permanent mock provider failure" in (detail.get("error") or "")


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_same_job_token_runs_bill_once(client, admin_token, db_session):
    execution_id = _create(client, admin_token, "SINGLE")
    worker = _make_worker(_ok_chat)
    assert worker.run_once() == 1
    assert worker.run_once() == 0  # nothing left QUEUED

    usage_count = db_session.query(UsageRecord).filter_by(execution_id=execution_id).count()
    reservation_count = db_session.query(QuotaReservation).filter_by(execution_id=execution_id).count()
    artifact_count = db_session.query(Artifact).filter_by(execution_id=execution_id).count()
    assert usage_count >= 1 and reservation_count == 1 and artifact_count == 1

    # Simulate a duplicate delivery of the same job token: replay must not
    # create a second usage charge or a second deliverable.
    with SessionLocal() as db:
        db.execute(
            text("UPDATE executions SET status='QUEUED' WHERE id=:id"), {"id": execution_id}
        )
        db.commit()
    assert worker.run_once() == 1
    db_session.expire_all()
    assert db_session.query(UsageRecord).filter_by(execution_id=execution_id).count() == usage_count
    assert db_session.query(QuotaReservation).filter_by(execution_id=execution_id).count() == reservation_count
    assert db_session.query(Artifact).filter_by(execution_id=execution_id).count() == artifact_count


# ---------------------------------------------------------------------------
# Worker interruption / startup recovery
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_orphaned_running_is_requeued_and_recovered(client, admin_token, db_session):
    execution_id = _create(client, admin_token, "SINGLE")
    old_heartbeat = datetime(2020, 1, 1, tzinfo=timezone.utc).isoformat()
    with SessionLocal() as db:
        db.execute(
            text("UPDATE executions SET status='RUNNING', job_token='orphan-token' WHERE id=:id"),
            {"id": execution_id},
        )
        seq = (
            db.execute(
                text("SELECT COALESCE(MAX(sequence), 0) FROM execution_events WHERE execution_id=:id"),
                {"id": execution_id},
            ).scalar()
            or 0
        ) + 1
        db.execute(
            text(
                "INSERT INTO execution_events (execution_id, event_type, payload, "
                "sequence, created_at, updated_at) VALUES (:id, 'CLAIMED', :payload, "
                ":seq, :now, :now)"
            ),
            {
                "id": execution_id,
                "payload": json.dumps({"worker_id": "dead-worker", "heartbeat_at": old_heartbeat}),
                "seq": seq,
                "now": old_heartbeat,
            },
        )
        db.commit()

    response = client.post("/executions/worker/recover", headers=_headers(admin_token))
    assert response.status_code == 200, response.text
    assert str(execution_id) in {str(item) for item in response.json()["requeued"]}
    assert _status(db_session, execution_id) == "QUEUED"
    assert "RECOVERED" in _event_types(db_session, execution_id)

    assert _make_worker(_ok_chat).run_once() == 1
    assert _status(db_session, execution_id) == "COMPLETED"


# ---------------------------------------------------------------------------
# SSE stored-events replay + live tail
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_api_worker_endpoints_and_auth(client, admin_token, user_token, db_session):
    execution_id = _create(client, admin_token, "SINGLE")
    # Bearer auth is still required on every lifecycle endpoint. Clear ambient
    # login cookies first so these requests carry no credentials at all (with
    # cookies present, the CSRF middleware correctly answers 403 instead).
    client.cookies.clear()
    assert client.post(f"/executions/{execution_id}/run").status_code == 401
    assert client.post("/executions/worker/run-once").status_code == 401
    # Non-admin cannot drive the global worker; cross-tenant access stays 404.
    assert client.post(
        "/executions/worker/run-once", headers=_headers(user_token)
    ).status_code == 403
    assert client.post(
        f"/executions/{execution_id}/run", headers=_headers(user_token)
    ).status_code == 404

    # The API-driven worker uses the default MockProvider chat function.
    response = client.post(
        f"/executions/{execution_id}/run", headers=_headers(admin_token)
    )
    assert response.status_code == 200, response.text
    assert response.json()["started"] is True
    assert _status(db_session, execution_id) == "COMPLETED"


@pytest.mark.mock
def test_sse_streams_stored_events_and_done(client, admin_token):
    execution_id = _create(client, admin_token, "SINGLE")
    assert _make_worker(_ok_chat).run_once() == 1

    with client.stream(
        "GET",
        f"/executions/{execution_id}/events",
        params={"poll_interval_ms": 50, "max_idle": 5},
        headers=_headers(admin_token),
    ) as response:
        assert response.status_code == 200, response.text
        body = response.read()

    text_body = body.decode("utf-8") if isinstance(body, bytes) else body
    assert "connected" in text_body
    assert "ANALYSIS" in text_body
    assert "COMPLETED" in text_body
    assert "done" in text_body
