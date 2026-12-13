"""Final integration probes (Beam).

End-to-end through TestClient + DB fixtures. No new features.
"""
from __future__ import annotations

import io
import os
import types

import pytest
import sqlalchemy

from tests.conftest import auth_headers
from app.db import SessionLocal
from app.models import Execution, ExecutionStatus
from app.workers.runner import ExecutionWorker, WorkerConfig


PROMPT = (
    "Analyze the supplied requirements, implement the deliverable, and then "
    "validate the result with clear acceptance criteria and a short summary."
)


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    try:
        from app.core.deps import reset_rate_limits

        reset_rate_limits()
    except Exception:
        pass
    yield
    try:
        from app.core.deps import reset_rate_limits

        reset_rate_limits()
    except Exception:
        pass


def _create_project(client, token):
    r = client.post("/projects", json={"name": "P"}, headers=auth_headers(token))
    assert r.status_code in (200, 201), r.text
    return int(r.json()["id"])


def _create_exec(client, token, project_id=None, **extra):
    payload = {"prompt": PROMPT, "mode": "SINGLE", "profile": "BALANCED"}
    if project_id is not None:
        payload["project_id"] = project_id
    payload.update(extra)
    r = client.post("/executions", json=payload, headers=auth_headers(token))
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


# --------------------------------------------------------------------------- 1
def test_full_flow_feedback_and_quality_history(client, admin_token, db_session):
    pid = _create_project(client, admin_token)
    data = b"quantum banana telescope notes for memory"
    files = {"file": ("notes.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{pid}/files", files=files, headers=auth_headers(admin_token))
    assert up.status_code == 201, up.text
    assert up.json()["memory_ingested"] is True

    eid = _create_exec(client, admin_token, project_id=pid)
    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="fi-worker", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    assert worker.run_by_id(eid) is True
    db_session.expire_all()
    row = db_session.query(Execution).filter_by(id=eid).first()
    assert str(getattr(row.status, "value", row.status)).upper() == "COMPLETED"

    fb = client.post(
        "/feedback",
        json={"execution_id": eid, "rating": 5, "accepted": True},
        headers=auth_headers(admin_token),
    )
    assert fb.status_code == 201, fb.text
    model_id = fb.json()["model_id"]
    stats = client.get(f"/feedback/models/{model_id}/stats", headers=auth_headers(admin_token))
    assert stats.status_code == 200, stats.text
    assert stats.json()["n_ratings"] >= 1

    eid2 = _create_exec(client, admin_token, project_id=pid)
    evs = client.get(f"/executions/{eid2}/events/list", headers=auth_headers(admin_token)).json()
    rd = [e for e in evs if e["event_type"] == "ROUTE_DECISION"]
    assert rd, "ROUTE_DECISION event missing"
    sb = rd[-1]["payload"].get("score_breakdown") or {}
    assert sb, "score_breakdown missing"
    assert any("quality_history_score" in (v or {}) for v in sb.values())


# --------------------------------------------------------------------------- 2
def test_approval_reject_and_approve(client, admin_token, db_session):
    eid = _create_exec(client, admin_token)
    db_session.execute(
        sqlalchemy.text("UPDATE executions SET status='AWAITING_APPROVAL' WHERE id=:id"),
        {"id": eid},
    )
    db_session.commit()

    r = client.post(f"/executions/{eid}/approve", json={"approved": False}, headers=auth_headers(admin_token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CANCELLED"

    eid2 = _create_exec(client, admin_token)
    db_session.execute(
        sqlalchemy.text("UPDATE executions SET status='AWAITING_APPROVAL' WHERE id=:id"),
        {"id": eid2},
    )
    db_session.commit()
    r2 = client.post(f"/executions/{eid2}/approve", json={"approved": True}, headers=auth_headers(admin_token))
    assert r2.status_code == 200, r2.text
    assert r2.json()["status"] == "QUEUED"
    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="ap-worker", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    assert worker.run_by_id(eid2) is True
    db_session.expire_all()
    row = db_session.query(Execution).filter_by(id=eid2).first()
    assert str(getattr(row.status, "value", row.status)).upper() == "COMPLETED"


# --------------------------------------------------------------------------- 3
def test_cancel_idempotent(client, admin_token, db_session):
    eid = _create_exec(client, admin_token)
    r = client.post(f"/executions/{eid}/cancel", headers=auth_headers(admin_token))
    assert r.status_code == 200, r.text
    assert r.json()["cancelled"] is True
    r2 = client.post(f"/executions/{eid}/cancel", headers=auth_headers(admin_token))
    assert r2.status_code == 200, r2.text
    assert r2.json()["cancelled"] is False


# --------------------------------------------------------------------------- 4
def test_mock_separation(client, admin_token, db_session, monkeypatch):
    monkeypatch.setenv("SKEPT_REQUIRE_REAL_PROVIDER", "true")
    import app.core.config as cfg

    monkeypatch.setattr(cfg, "settings", types.SimpleNamespace(is_production=False), raising=False)
    import app.api.executions as exmod

    monkeypatch.setattr(exmod, "settings", types.SimpleNamespace(is_production=False), raising=False)
    import app.services.router as router_mod

    class BoomRouter:
        def route(self, *a, **k):
            raise RuntimeError("no provider")

    monkeypatch.setattr(router_mod, "ModelRouter", BoomRouter)
    monkeypatch.setattr("app.services.router.ModelRouter", BoomRouter)

    r = client.post("/executions", json={"prompt": PROMPT, "mode": "SINGLE"}, headers=auth_headers(admin_token))
    assert r.status_code == 503, r.text

    monkeypatch.delenv("SKEPT_REQUIRE_REAL_PROVIDER", raising=False)
    monkeypatch.setattr(cfg, "settings", types.SimpleNamespace(is_production=False), raising=False)
    monkeypatch.setattr(exmod, "settings", types.SimpleNamespace(is_production=False), raising=False)
    monkeypatch.setattr(router_mod, "ModelRouter", BoomRouter)
    monkeypatch.setattr("app.services.router.ModelRouter", BoomRouter)
    r2 = client.post("/executions", json={"prompt": PROMPT, "mode": "SINGLE"}, headers=auth_headers(admin_token))
    assert r2.status_code == 201, r2.text


# --------------------------------------------------------------------------- 5
def test_crash_recovery(client, admin_token, db_session):
    eid = _create_exec(client, admin_token)
    db_session.execute(
        sqlalchemy.text("UPDATE executions SET status='RUNNING', job_token='orphan-token' WHERE id=:id"),
        {"id": eid},
    )
    db_session.commit()
    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="recovery-worker", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    ids = worker.recovery_on_startup()
    assert str(eid) in [str(i) for i in ids]
    db_session.expire_all()
    row = db_session.query(Execution).filter_by(id=eid).first()
    assert str(getattr(row.status, "value", row.status)).upper() == "QUEUED"
    assert worker.run_by_id(eid) is True


# --------------------------------------------------------------------------- 6
def test_token_usage_unknown_without_usage(client, admin_token, db_session):
    eid = _create_exec(client, admin_token)

    def chat(task, model_id, messages):
        return {"content": "mock deliverable"}

    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        chat_fn=chat,
        config=WorkerConfig(worker_id="usage-worker2", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    assert worker.run_by_id(eid) is True
    db_session.expire_all()
    from app.models import UsageRecord

    rows = db_session.query(UsageRecord).filter_by(execution_id=eid).all()
    assert rows, "expected usage record"
    assert all((r.input_tokens is None) for r in rows)
    assert all((r.output_tokens is None) for r in rows)


# --------------------------------------------------------------------------- 7
def test_file_delete_removes_memory(client, admin_token, db_session):
    pid = _create_project(client, admin_token)
    token = "UNIQTOKEN123"
    files = {"file": ("notes.txt", io.BytesIO(token.encode()), "text/plain")}
    up = client.post(f"/projects/{pid}/files", files=files, headers=auth_headers(admin_token))
    assert up.status_code == 201, up.text
    fid = up.json()["id"]

    s1 = client.post(f"/projects/{pid}/search", json={"query": token, "k": 5}, headers=auth_headers(admin_token))
    assert s1.status_code == 200
    assert len(s1.json()) >= 1

    d = client.delete(f"/projects/{pid}/files/{fid}", headers=auth_headers(admin_token))
    assert d.status_code == 200, d.text

    s2 = client.post(f"/projects/{pid}/search", json={"query": token, "k": 5}, headers=auth_headers(admin_token))
    assert s2.status_code == 200
    assert all(token not in str(r) for r in s2.json())


# --------------------------------------------------------------------------- 8
def test_onboarding_endpoints(client, admin_token, user_token, db_session, monkeypatch):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    r = client.get("/onboarding/status", headers=auth_headers(admin_token))
    assert r.status_code == 200, r.text

    r2 = client.get("/onboarding/status", headers=auth_headers(user_token))
    assert r2.status_code in (401, 403), r2.text

    r3 = client.get("/onboarding/status")
    assert r3.status_code in (401, 403), r3.text

    r4 = client.post("/onboarding/sync", headers=auth_headers(admin_token))
    assert r4.status_code in (501, 200), r4.text
    low = r4.text.lower()
    assert "super-secret" not in low