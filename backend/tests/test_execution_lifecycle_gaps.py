"""Lifecycle gap regression suite (Beam).

Covers rejected approval, cancellation release, mock separation in production,
token usage recording, and worker crash recovery.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core.deps import reset_rate_limits
from app.db import SessionLocal
from app.models import Execution, ExecutionStatus
from app.services.budget_guard import (
    balance,
    budget_reservations,
    reconcile,
    reserve,
    set_budget,
)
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


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _create(client, token, **extra):
    payload = {"prompt": PROMPT, "mode": "SINGLE", "profile": "BALANCED"}
    payload.update(extra)
    r = client.post("/executions", json=payload, headers=_headers(token))
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def _org_user_ids(db_session, admin_token):
    # Resolve org/user from the first execution created by admin.
    from app.models import User

    user = db_session.query(User).filter_by(email="admin@test.com").first()
    assert user is not None
    return user.organization_id, user.id


def test_rejected_approval_releases_budget_reservation(client, admin_token, db_session, monkeypatch):
    eid = _create(client, admin_token)
    db_session.execute(
        text("UPDATE executions SET status='AWAITING_APPROVAL' WHERE id=:id"), {"id": eid}
    )
    db_session.commit()

    org_id, user_id = _org_user_ids(db_session, admin_token)
    set_budget(db_session, scope="org", scope_id=org_id, limit_usd=1.00)
    set_budget(db_session, scope="user", scope_id=f"{org_id}:{user_id}", limit_usd=1.00)
    res = reserve(
        db_session, org_id=org_id, user_id=user_id, amount_usd=0.25, execution_id=eid
    )
    assert res.id is not None

    before = balance(db_session, scope="org", scope_id=org_id)["remaining_usd"]

    r = client.post(
        f"/executions/{eid}/approve", json={"approved": False}, headers=_headers(admin_token)
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CANCELLED"
    db_session.expire_all()
    assert db_session.query(Execution).filter_by(id=eid).first().status == ExecutionStatus.CANCELLED

    after = balance(db_session, scope="org", scope_id=org_id)["remaining_usd"]
    assert after == pytest.approx(1.00)


def test_cancel_releases_budget_reservation_and_is_idempotent(client, admin_token, db_session):
    eid = _create(client, admin_token)
    org_id, user_id = _org_user_ids(db_session, admin_token)
    set_budget(db_session, scope="org", scope_id=org_id, limit_usd=1.00)
    set_budget(db_session, scope="user", scope_id=f"{org_id}:{user_id}", limit_usd=1.00)
    reserve(db_session, org_id=org_id, user_id=user_id, amount_usd=0.25, execution_id=eid)

    before_cancel = balance(db_session, scope="org", scope_id=org_id)["remaining_usd"]
    r = client.post(f"/executions/{eid}/cancel", headers=_headers(admin_token))
    assert r.status_code == 200, r.text
    assert r.json()["cancelled"] is True
    db_session.expire_all()
    after_cancel = balance(db_session, scope="org", scope_id=org_id)["remaining_usd"]
    assert after_cancel > before_cancel

    # idempotent second cancel
    r2 = client.post(f"/executions/{eid}/cancel", headers=_headers(admin_token))
    assert r2.status_code == 200, r2.text
    assert r2.json()["cancelled"] is False


def test_mock_separation_production_env(client, admin_token, db_session, monkeypatch):
    monkeypatch.setenv("SKEPT_REQUIRE_REAL_PROVIDER", "true")
    monkeypatch.setattr("app.api.executions.settings", SimpleNamespace(is_production=False), raising=False)
    # force router to raise so generic except is reached
    import app.services.router as router_mod

    class BoomRouter:
        def route(self, *a, **k):
            raise RuntimeError("no provider")

    monkeypatch.setattr(router_mod, "ModelRouter", BoomRouter)
    # also patch the name imported inside _route
    monkeypatch.setattr("app.services.router.ModelRouter", BoomRouter)

    r = client.post(
        "/executions", json={"prompt": PROMPT, "mode": "SINGLE"}, headers=_headers(admin_token)
    )
    assert r.status_code == 503, r.text
    assert "no eligible real provider configured" in r.text


def test_mock_separation_production_settings(client, admin_token, db_session, monkeypatch):
    monkeypatch.delenv("SKEPT_REQUIRE_REAL_PROVIDER", raising=False)
    monkeypatch.setattr("app.core.config.settings", SimpleNamespace(is_production=True), raising=False)
    monkeypatch.setattr("app.api.executions.settings", SimpleNamespace(is_production=True), raising=False)

    import app.services.router as router_mod

    class BoomRouter:
        def route(self, *a, **k):
            raise RuntimeError("no provider")

    monkeypatch.setattr(router_mod, "ModelRouter", BoomRouter)
    monkeypatch.setattr("app.services.router.ModelRouter", BoomRouter)

    r = client.post(
        "/executions", json={"prompt": PROMPT, "mode": "SINGLE"}, headers=_headers(admin_token)
    )
    assert r.status_code == 503, r.text


def test_mock_fallback_dev_unchanged(client, admin_token, db_session, monkeypatch):
    monkeypatch.delenv("SKEPT_REQUIRE_REAL_PROVIDER", raising=False)
    monkeypatch.setattr("app.core.config.settings", SimpleNamespace(is_production=False), raising=False)
    monkeypatch.setattr("app.api.executions.settings", SimpleNamespace(is_production=False), raising=False)

    import app.services.router as router_mod

    class BoomRouter:
        def route(self, *a, **k):
            raise RuntimeError("no provider")

    monkeypatch.setattr(router_mod, "ModelRouter", BoomRouter)
    monkeypatch.setattr("app.services.router.ModelRouter", BoomRouter)

    r = client.post(
        "/executions", json={"prompt": PROMPT, "mode": "SINGLE"}, headers=_headers(admin_token)
    )
    assert r.status_code == 201, r.text


def test_token_usage_recording_from_provider_response(client, admin_token, db_session):
    from app.workers.runner import ExecutionWorker, WorkerConfig

    eid = _create(client, admin_token)

    def chat(task, model_id, messages):
        return {
            "content": "mock deliverable",
            "usage": {"input_tokens": 12, "output_tokens": 9, "cost_usd": 0.001},
            "is_mock": True,
        }

    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        chat_fn=chat,
        config=WorkerConfig(worker_id="usage-worker", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    assert worker.run_by_id(eid) is True
    db_session.expire_all()
    from app.models import UsageRecord

    rows = db_session.query(UsageRecord).filter_by(execution_id=eid).all()
    assert rows, "expected usage record"
    assert any((r.input_tokens or 0) == 12 for r in rows)
    assert any((r.output_tokens or 0) == 9 for r in rows)


def test_recovery_on_startup_requeues_running(client, admin_token, db_session):
    eid = _create(client, admin_token)
    db_session.execute(
        text("UPDATE executions SET status='RUNNING', job_token='orphan-token' WHERE id=:id"),
        {"id": eid},
    )
    db_session.commit()

    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="recovery-worker", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    ids = worker.recovery_on_startup()
    db_session.expire_all()
    assert str(eid) in [str(i) for i in ids]
    row = db_session.query(Execution).filter_by(id=eid).first()
    assert str(getattr(row.status, "value", row.status)).upper() == "QUEUED"