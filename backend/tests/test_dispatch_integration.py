"""Phase 2 dispatch integration tests (adaptive / semantic / budget guard).

All inference is canned or labeled mock. The tests exercise the *wiring*
between the API, worker and the Phase 2 services without modifying their
frozen internals.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core.deps import reset_rate_limits
from app.db import SessionLocal
from app.models import (
    AuditLog,
    Model,
    ModelPricing,
    Organization,
    Provider,
    RoutingPolicy,
)
from app.services.adaptive_controller import AdaptiveController
from app.services.orchestration import AgentOrchestrator
from app.workers.runner import ExecutionWorker, InMemoryExecutionStore, WorkerConfig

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


def _create(client, token: str, **extra) -> int:
    payload = {"prompt": PROMPT, "mode": "SINGLE", "profile": "BALANCED"}
    payload.update(extra)
    response = client.post("/executions", json=payload, headers=_headers(token))
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def _status(db, execution_id: int) -> str:
    value = db.execute(
        text("SELECT status FROM executions WHERE id=:id"), {"id": execution_id}
    ).scalar()
    return str(value)


def _events(db, execution_id: int, event_type: str) -> list[dict]:
    rows = (
        db.execute(
            text(
                "SELECT payload FROM execution_events "
                "WHERE execution_id=:id AND event_type=:type ORDER BY sequence, id"
            ),
            {"id": execution_id, "type": event_type},
        )
        .scalars()
        .all()
    )
    out = []
    for row in rows:
        out.append(json.loads(row) if isinstance(row, str) else (row or {}))
    return out


def _event_types(db, execution_id: int) -> list[str]:
    return [
        str(row[0])
        for row in db.execute(
            text(
                "SELECT event_type FROM execution_events "
                "WHERE execution_id=:id ORDER BY sequence, id"
            ),
            {"id": execution_id},
        ).all()
    ]


def _task_metadata(db, execution_id: int) -> dict:
    row = db.execute(
        text("SELECT input FROM execution_tasks WHERE execution_id=:id ORDER BY id LIMIT 1"),
        {"id": execution_id},
    ).scalar()
    data = json.loads(row) if isinstance(row, str) else (row or {})
    return data.get("metadata") or {}


class _FakeOrchestrator:
    """Records dispatch kwargs; optionally emits adaptive lifecycle events."""

    def __init__(self, *, emit_approval: bool = False) -> None:
        self.calls: list[dict] = []
        self.emit_approval = emit_approval
        self.runs = 0

    async def dispatch(self, mode, tasks, **kwargs):
        self.calls.append(kwargs)
        self.runs += 1
        if self.emit_approval and self.runs == 1:
            progress = kwargs.get("progress_callback")
            progress(
                "plan_revision",
                {"revision": 1, "changes": ["add_task"], "reason": "scope change"},
            )
            progress(
                "approval_required",
                {
                    "revision": 1,
                    "reason": "cost increase above threshold",
                    "changes": ["add_task"],
                },
            )
        return SimpleNamespace(
            status="COMPLETED",
            runs=[],
            outputs={"t1": "mock deliverable"},
            artifacts={},
            checkpoints={},
            total_cost_usd=0.0,
            total_tokens=0,
            duration_s=0.0,
        )


def _worker(orchestrator, **config):
    return ExecutionWorker(
        db_session_factory=SessionLocal,
        orchestrator=orchestrator,
        config=WorkerConfig(
            worker_id="integration-worker",
            provider_timeout_s=1.0,
            max_duration_s=5.0,
            poll_interval_s=0.01,
            **config,
        ),
    )


# ---------------------------------------------------------------------------
# Semantic classification
# ---------------------------------------------------------------------------


def test_deterministic_fallback_when_classifier_none(
    client, admin_token, db_session, monkeypatch
):
    import app.services.analysis_model as analysis_model
    import app.services.semantic_classifier as semantic_classifier

    monkeypatch.setattr(
        analysis_model, "get_analysis_classifier", lambda db=None: (None, "blocked: no analysis model")
    )
    seen = []
    real_classify = semantic_classifier.classify

    def spy(prompt, context=None, *, classifier=None):
        seen.append(classifier)
        return real_classify(prompt, context, classifier=classifier)

    monkeypatch.setattr(semantic_classifier, "classify", spy)

    execution_id = _create(client, admin_token)
    assert seen and seen[0] is None  # deterministic profile used verbatim
    analysis = _events(db_session, execution_id, "ANALYSIS")[0]
    assert analysis["task_profile"]["classification_source"] == "deterministic"
    assert analysis["classification"]["escalated"] is False
    assert analysis["classification"]["cost_usd"] == 0
    assert _status(db_session, execution_id) == "QUEUED"


def test_analysis_failure_does_not_block_execution(client, admin_token, db_session, monkeypatch):
    import app.services.semantic_classifier as semantic_classifier

    def boom(*args, **kwargs):
        raise RuntimeError("analysis model unavailable")

    monkeypatch.setattr(semantic_classifier, "classify", boom)
    execution_id = _create(client, admin_token)
    assert _status(db_session, execution_id) == "QUEUED"
    fallbacks = _events(db_session, execution_id, "analysis_fallback")
    assert fallbacks and "analysis model unavailable" in fallbacks[0]["error"]
    # The deterministic ANALYSIS event is still written for planner/router.
    assert _events(db_session, execution_id, "ANALYSIS")


def test_hybrid_profile_is_passed_to_planner_and_router(
    client, admin_token, db_session, monkeypatch
):
    import app.services.semantic_classifier as semantic_classifier
    from app.services.task_profile import TaskProfile

    hybrid = TaskProfile(
        intent=PROMPT,
        complexity=4,
        deliverable="validated report",
        secondary_domains=["software", "data"],
        needs_validation=True,
        classification_source="hybrid",
    )
    monkeypatch.setattr(
        semantic_classifier,
        "classify",
        lambda prompt, context=None, *, classifier=None: semantic_classifier.Classification(
            profile=hybrid,
            source="hybrid",
            confidence=0.91,
            escalated=True,
            cost_usd=0.001,
            cached=False,
        ),
    )
    execution_id = _create(client, admin_token)
    analysis = _events(db_session, execution_id, "ANALYSIS")[0]
    assert analysis["classification"]["source"] == "hybrid"
    assert analysis["needs_validation"] is True
    assert analysis["complexity"] == 4
    assert _status(db_session, execution_id) == "QUEUED"


# ---------------------------------------------------------------------------
# Strategy from estimation
# ---------------------------------------------------------------------------


def test_strategy_from_estimation_wins_over_static_recommended_mode(
    client, admin_token, db_session, monkeypatch
):
    import app.api.executions as executions_api
    import app.services.semantic_classifier as semantic_classifier
    from app.services.task_profile import TaskProfile

    # Static analyzer recommendation stays SINGLE (short prompt); the crafted
    # profile + priced candidates make estimation choose a fanned-out mode.
    crafted = TaskProfile(
        intent="summarize this",
        complexity=5,
        deliverable="validated report",
        primary_domain="multi",
        secondary_domains=["software", "data"],
        needs_validation=True,
        classification_source="hybrid",
    )
    monkeypatch.setattr(
        semantic_classifier,
        "classify",
        lambda prompt, context=None, *, classifier=None: semantic_classifier.Classification(
            profile=crafted,
            source="hybrid",
            confidence=0.9,
            escalated=True,
            cost_usd=0.001,
            cached=False,
        ),
    )
    candidates = [
        {
            "model_id": "m1",
            "id": "m1",
            "bench_score": 0.95,
            "latency_ms": 100,
            "input_price": 1.0,
            "output_price": 2.0,
        },
        {
            "model_id": "m2",
            "id": "m2",
            "bench_score": 0.90,
            "latency_ms": 100,
            "input_price": 0.5,
            "output_price": 1.0,
        },
    ]
    monkeypatch.setattr(executions_api, "_routing_candidates", lambda db: list(candidates))

    response = client.post(
        "/executions",
        json={
            "prompt": "summarize this",
            "mode": "SINGLE",
            "strategy": "MAX_QUALITY",
        },
        headers=_headers(admin_token),
    )
    assert response.status_code == 201, response.text
    execution_id = int(response.json()["id"])
    analysis = _events(db_session, execution_id, "ANALYSIS")[0]
    # The crafted profile's static recommended strategy is SINGLE; the
    # estimation-driven choice must win in the analysis passed to router.
    assert analysis["task_profile"]["recommended_strategy"] == "SINGLE"
    choice = analysis["strategy_choice"]
    assert choice["mode"] != "SINGLE"  # estimation-driven winner
    assert analysis["recommended_mode"] == choice["mode"]
    estimates = _events(db_session, execution_id, "STRATEGY_ESTIMATE")[0]
    assert estimates["mode"] == choice["mode"]
    assert any(item.get("expected_cost") is not None for item in estimates["alternatives"])
    route = _events(db_session, execution_id, "ROUTE_DECISION")[0]
    assert route["chosen_mode"] == choice["mode"]
    assert _task_metadata(db_session, execution_id)["chosen_mode"] == choice["mode"]


# ---------------------------------------------------------------------------
# Adaptive worker wiring
# ---------------------------------------------------------------------------


def test_adaptive_dispatch_uses_reservation_budget_remaining(
    client, admin_token, db_session, monkeypatch
):
    execution_id = _create(client, admin_token, adaptive=True)
    assert _task_metadata(db_session, execution_id)["adaptive"] is True
    fake = _FakeOrchestrator()
    monkeypatch.setattr(
        "app.api.executions._worker", lambda: _worker(fake)
    )
    response = client.post(f"/executions/{execution_id}/run", headers=_headers(admin_token))
    assert response.status_code == 200, response.text
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["adaptive"] is True
    controller = call["adaptive_controller"]
    assert controller is not None
    assert controller.budget_remaining == pytest.approx(0.05)
    config_events = _events(db_session, execution_id, "ADAPTIVE_CONFIG")
    assert config_events and config_events[0]["budget_remaining"] == pytest.approx(0.05)


def test_adaptive_reroutes_pending_task_on_provider_degraded():
    router_calls: list[str] = []

    def router(task, reason, info):
        router_calls.append(str(task.get("id")))
        return "backup-model"

    def chat(task, model_id, messages):
        return {
            "content": "mock ok",
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "is_mock": True,
        }

    controller = AdaptiveController(router=router, budget_remaining=1.0)
    worker = ExecutionWorker(
        store=InMemoryExecutionStore(),
        orchestrator=AgentOrchestrator(chat, max_duration_s=5.0),
        adaptive_controller=controller,
    )
    worker.store.seed(
        {
            "id": "degraded-1",
            "status": "QUEUED",
            "job_token": "tok",
            "prompt": "mock prompt",
            "mode": "SAME_MODEL_MULTI",
            "tasks": [
                {"id": "t1", "role": "agent", "task": "one", "depends_on": [], "max_retries": 0},
                {
                    "id": "t2",
                    "role": "agent",
                    "task": "two",
                    "depends_on": ["t1"],
                    "max_retries": 0,
                    "metadata": {"adaptive": True, "provider_health": "degraded"},
                },
            ],
        }
    )
    result = worker.run_by_id("degraded-1")
    assert result is True
    types = [event["event_type"] for event in worker.store.events]
    assert "plan_revision" in types
    assert "task_reassigned" in types
    assert router_calls and router_calls[0] == "t2"
    revision = next(e for e in worker.store.events if e["event_type"] == "plan_revision")
    assert revision["payload"]["plan_version"] >= 2


def test_adaptive_disabled_by_config_keeps_dispatch_legacy(
    client, admin_token, db_session, monkeypatch
):
    from app.core import config

    monkeypatch.setenv("SKEPT_ADAPTIVE_ENABLED", "false")
    assert config.skept_adaptive_enabled() is False
    execution_id = _create(client, admin_token, adaptive=True)
    fake = _FakeOrchestrator()
    monkeypatch.setattr("app.api.executions._worker", lambda: _worker(fake))
    response = client.post(f"/executions/{execution_id}/run", headers=_headers(admin_token))
    assert response.status_code == 200, response.text
    assert fake.calls[0]["adaptive"] is False
    assert fake.calls[0]["adaptive_controller"] is None


# ---------------------------------------------------------------------------
# Approval flow
# ---------------------------------------------------------------------------


def test_approval_required_pauses_and_approve_resumes(
    client, admin_token, db_session, monkeypatch
):
    execution_id = _create(client, admin_token, adaptive=True)
    fake = _FakeOrchestrator(emit_approval=True)
    monkeypatch.setattr("app.api.executions._worker", lambda: _worker(fake))

    run = client.post(f"/executions/{execution_id}/run", headers=_headers(admin_token))
    assert run.status_code == 200, run.text
    db_session.expire_all()
    assert _status(db_session, execution_id) == "AWAITING_APPROVAL"
    assert _events(db_session, execution_id, "approval_required")
    plan_revisions = _events(db_session, execution_id, "plan_revision")
    assert plan_revisions and plan_revisions[0]["plan_version"] == 2
    # The paused execution is not re-claimed as a normal queued job.
    assert fake.runs == 1

    approved = client.post(
        f"/executions/{execution_id}/approve",
        json={"approved": True},
        headers=_headers(admin_token),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "QUEUED"
    assert approved.json()["requeued"] is True
    db_session.expire_all()
    assert _status(db_session, execution_id) == "QUEUED"

    resumed = client.post(f"/executions/{execution_id}/run", headers=_headers(admin_token))
    assert resumed.status_code == 200, resumed.text
    db_session.expire_all()
    assert _status(db_session, execution_id) == "COMPLETED"
    assert fake.runs == 2


def test_approval_event_and_audit_written(client, admin_token, db_session):
    execution_id = _create(client, admin_token)
    db_session.execute(
        text("UPDATE executions SET status='AWAITING_APPROVAL' WHERE id=:id"),
        {"id": execution_id},
    )
    db_session.commit()

    response = client.post(
        f"/executions/{execution_id}/approve",
        json={"approved": False},
        headers=_headers(admin_token),
    )
    assert response.status_code == 200, response.text
    db_session.expire_all()
    assert _status(db_session, execution_id) == "CANCELLED"
    denied = _events(db_session, execution_id, "approval_denied")
    assert denied and denied[0]["approved"] is False
    audit = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.action == "execution.approval",
            AuditLog.resource_id == str(execution_id),
        )
        .all()
    )
    assert audit and audit[0].details["approved"] is False


def test_real_orchestrator_approval_pauses_without_spend(client, admin_token, db_session):
    execution_id = _create(client, admin_token, adaptive=True, mode="SAME_MODEL_MULTI")

    def chat(task, model_id, messages):
        if str(getattr(task, "id", "")) == "t1":
            raise RuntimeError("missing capability: vision")
        return {
            "content": "mock deliverable",
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "is_mock": True,
        }

    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        chat_fn=chat,
        config=WorkerConfig(
            worker_id="approval-worker", provider_timeout_s=1.0, max_duration_s=5.0
        ),
    )
    assert worker.run_by_id(execution_id) is True
    db_session.expire_all()
    assert _status(db_session, execution_id) == "AWAITING_APPROVAL"
    assert _events(db_session, execution_id, "approval_required")
    assert _events(db_session, execution_id, "plan_revision")
    # No spend is recorded while the revision awaits a tenant decision.
    total = db_session.execute(
        text("SELECT total_cost FROM executions WHERE id=:id"), {"id": execution_id}
    ).scalar()
    assert not total


def test_no_auto_approval_of_paused_execution(client, admin_token, db_session):
    execution_id = _create(client, admin_token, adaptive=True)
    db_session.execute(
        text("UPDATE executions SET status='AWAITING_APPROVAL' WHERE id=:id"),
        {"id": execution_id},
    )
    db_session.commit()
    worker = _worker(_FakeOrchestrator())
    assert worker.run_once() == 0
    db_session.expire_all()
    assert _status(db_session, execution_id) == "AWAITING_APPROVAL"


def test_approve_requires_pending_status(client, admin_token, db_session):
    execution_id = _create(client, admin_token)
    response = client.post(
        f"/executions/{execution_id}/approve",
        json={"approved": True},
        headers=_headers(admin_token),
    )
    assert response.status_code == 409
    assert _status(db_session, execution_id) == "QUEUED"


def test_approve_is_tenant_isolated(client, admin_token, user_token, db_session):
    execution_id = _create(client, admin_token)
    db_session.execute(
        text("UPDATE executions SET status='AWAITING_APPROVAL' WHERE id=:id"),
        {"id": execution_id},
    )
    db_session.commit()
    response = client.post(
        f"/executions/{execution_id}/approve",
        json={"approved": True},
        headers=_headers(user_token),
    )
    assert response.status_code == 404
    db_session.expire_all()
    assert _status(db_session, execution_id) == "AWAITING_APPROVAL"
    assert not _events(db_session, execution_id, "approval_granted")


# ---------------------------------------------------------------------------
# Hard budget guard
# ---------------------------------------------------------------------------


def _unpriced_model(db_session, name: str = "unpriced-model"):
    org = db_session.query(Organization).filter_by(slug="test-org").first()
    provider = Provider(
        name=f"p-{name}",
        kind="mock",
        organization_id=org.id,
        is_enabled=True,
        is_healthy=True,
        is_mock=True,
    )
    db_session.add(provider)
    db_session.flush()
    model = Model(
        provider_id=provider.id,
        organization_id=org.id,
        name=name,
        is_enabled=True,
        is_verified=True,
        context_window=128000,
    )
    db_session.add(model)
    db_session.flush()
    # Canonical eligibility (RU-12/14 unification) requires declared
    # capabilities + known context — a real registry model has both.
    from app.models import ModelCapability

    db_session.add(ModelCapability(model_id=model.id, capability="code"))
    db_session.commit()
    return org, model


def test_budget_guard_hard_mode_blocks_unknown_price_dispatch(client, admin_token, db_session):
    org, model = _unpriced_model(db_session)
    db_session.add(
        RoutingPolicy(
            organization_id=org.id,
            name="hard-budget-policy",
            thresholds={"hard_budget": True},
            is_default=True,
            is_active=True,
        )
    )
    db_session.commit()

    response = client.post(
        "/executions",
        json={"prompt": PROMPT, "manual_model": model.name},
        headers=_headers(admin_token),
    )
    assert response.status_code == 201, response.text
    execution_id = int(response.json()["id"])
    db_session.expire_all()
    assert _status(db_session, execution_id) == "FAILED"
    events = _event_types(db_session, execution_id)
    assert "BUDGET_GUARD_BLOCKED" in events
    assert "QUEUED" not in events
    blocked = _events(db_session, execution_id, "BUDGET_GUARD_BLOCKED")[0]
    assert "unknown pricing with hard budget" in blocked["reason"]
    assert "not silently mock" not in blocked["reason"]  # clear reason, no fake success


def test_explicit_hard_budget_flag_blocks_manual_unknown_price(
    client, admin_token, db_session
):
    _, model = _unpriced_model(db_session, "explicit-unpriced")
    response = client.post(
        "/executions",
        json={"prompt": PROMPT, "hard_budget": True, "manual_model": model.name},
        headers=_headers(admin_token),
    )
    assert response.status_code == 201, response.text
    execution_id = int(response.json()["id"])
    db_session.expire_all()
    assert _status(db_session, execution_id) == "FAILED"
    assert _events(db_session, execution_id, "BUDGET_GUARD_BLOCKED")


def test_hard_budget_with_priced_model_keeps_legacy_dispatch(
    client, admin_token, db_session
):
    org, model = _unpriced_model(db_session, "priced-model")
    db_session.add(
        ModelPricing(
            model_id=model.id,
            input_cost_per_1m=1.0,
            output_cost_per_1m=2.0,
            currency="USD",
        )
    )
    db_session.add(
        RoutingPolicy(
            organization_id=org.id,
            name="hard-budget-policy",
            thresholds={"hard_budget": True},
            is_default=True,
            is_active=True,
        )
    )
    db_session.commit()
    response = client.post(
        "/executions",
        json={"prompt": PROMPT, "manual_model": model.name},
        headers=_headers(admin_token),
    )
    assert response.status_code == 201, response.text
    execution_id = int(response.json()["id"])
    db_session.expire_all()
    assert _status(db_session, execution_id) == "QUEUED"
    assert not _events(db_session, execution_id, "BUDGET_GUARD_BLOCKED")
    assert _task_metadata(db_session, execution_id)["hard_budget"] is True


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def test_adaptive_settings_defaults_and_env_overrides(monkeypatch):
    from app.core import config

    assert config.settings.SKEPT_ADAPTIVE_ENABLED is True
    assert config.settings.SKEPT_REQUIRE_APPROVAL_ON_COST_INCREASE_PCT == pytest.approx(10)
    assert config.settings.SKEPT_MAX_ADAPTIVE_REVISIONS == 3

    monkeypatch.setenv("SKEPT_ADAPTIVE_ENABLED", "false")
    monkeypatch.setenv("SKEPT_REQUIRE_APPROVAL_ON_COST_INCREASE_PCT", "7.5")
    monkeypatch.setenv("SKEPT_MAX_ADAPTIVE_REVISIONS", "5")
    assert config.skept_adaptive_enabled() is False
    assert config.skept_require_approval_on_cost_increase_pct() == pytest.approx(7.5)
    assert config.skept_max_adaptive_revisions() == 5
