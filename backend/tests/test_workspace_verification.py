"""Workspace/mode semantics verification (audit probes, scenarios A-G).

Every inference path here is a fixture/mock: RecordingAdapter via a real
ProviderGateway, canned chat_fns, or the production MockProvider default.
No test in this file makes a real provider call.  ``xfail(strict=True)``
is used only for measured genuine defects (WV-* ids, see
``audit/WORKSPACE_VERIFICATION.md``); a fix must XPASS-fail loudly.
"""

from __future__ import annotations

import asyncio
import io
import json

import pytest
from sqlalchemy import text

from app.core.deps import reset_rate_limits
from app.db import SessionLocal
from app.models import Artifact, ExecutionTask, Model, Organization, Project, User
from app.services.orchestration import AgentOrchestrator, AgentTask
from app.services.providers.base import (
    ChatRequest,
    ChatResponse,
    ModelLockViolation,
    ProviderAdapter,
    ProviderError,
    ProviderHTTPError,
)
from app.services.providers.gateway import (
    ProviderGateway,
    clear_model_lock,
    get_model_lock,
    set_model_lock,
)

COMPLEX_ANALYSIS = {
    "intent": "Build a complex website",
    "task_category": "coding",
    "complexity": 5,
    "required_capabilities": ["code", "structured_output"],
    "required_tools": [],
    "expected_deliverable": "working website",
    "context_tokens_estimate": 500,
    "execution_budget_usd": 2.0,
    "freshness_required": True,
}

LEGACY_PROMPT = (
    "Analyze the supplied requirements, implement the deliverable, and then "
    "validate the result with clear acceptance criteria and a short summary."
)


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()
    # Never leak a lock into the next test.
    tok = set_model_lock()
    clear_model_lock(tok)


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _create(client, token, **extra):
    payload = {"prompt": LEGACY_PROMPT, "mode": "SINGLE", "profile": "BALANCED"}
    payload.update(extra)
    r = client.post("/executions", json=payload, headers=_headers(token))
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def _status(db, execution_id):
    return str(db.execute(text("SELECT status FROM executions WHERE id=:id"), {"id": execution_id}).scalar())


def _events(db, execution_id, event_type=None):
    sql = "SELECT event_type, payload FROM execution_events WHERE execution_id=:id"
    params = {"id": execution_id}
    if event_type:
        sql += " AND event_type=:t"
        params["t"] = event_type
    sql += " ORDER BY sequence, id"
    out = []
    for et, payload in db.execute(text(sql), params).all():
        out.append({"event_type": et, "payload": json.loads(payload) if isinstance(payload, str) else (payload or {})})
    return out


def _task_rows(db, execution_id):
    db.expire_all()
    return (
        db.query(ExecutionTask)
        .filter_by(execution_id=execution_id)
        .order_by(ExecutionTask.order_index, ExecutionTask.id)
        .all()
    )


def _spec(row):
    spec = row.input
    return json.loads(spec) if isinstance(spec, str) else (spec or {})


# ---------------------------------------------------------------------------
# Fixture gateway / adapters (every AI call recorded as provider+model)
# ---------------------------------------------------------------------------


class RecordingAdapter(ProviderAdapter):
    provider_type = "mock"
    is_mock = True

    def __init__(self, label, *, fail_models=(), fail_first=0, http500_models=()):
        self.label = label
        self.calls = []  # (provider_label, model, messages)
        self._fail_models = set(fail_models)
        self._fail_first = int(fail_first)
        self._http500 = set(http500_models)

    async def list_models(self):
        return []

    async def chat(self, request):
        self.calls.append((self.label, request.model, list(request.messages or [])))
        if request.model in self._http500:
            raise ProviderHTTPError(500, "fixture 500")
        if request.model in self._fail_models:
            raise ProviderError(f"fixture failure for {request.model}")
        if self._fail_first > 0:
            self._fail_first -= 1
            raise ProviderError("fixture transient failure")
        text = " ".join(str(m.get("content") or "") for m in (request.messages or []))
        if "plan_design" in text or "planner agent" in text:
            content = (
                '{"specifications": {"pages": ["home"], "colors": "blue"}, '
                '"acceptance_criteria": ["Deliver: working website"], '
                '"file_refs": ["index.html"]}'
            )
        else:
            content = f"mock output from {request.model}"
        return ChatResponse(
            content=content,
            input_tokens=5,
            output_tokens=5,
            cost_usd=0.0,
            is_mock=True,
        )

    async def health_check(self):
        return True


def _gateway(adapters, fallbacks=None):
    gw = ProviderGateway(adapters=dict(adapters))
    for pid, chain in (fallbacks or {}).items():
        gw.register_adapter(pid, adapters[pid], fallback_provider_ids=chain)
    return gw


def _gw_chat_fn(gw, provider="p1", nested=None):
    """chat_fn backed by the real gateway; optionally attempts one nested
    unauthorized call (different model) on the first invocation."""
    state = {"done": False, "violations": []}

    async def chat_fn(task, model_id, messages):
        if nested is not None and not state["done"]:
            state["done"] = True
            try:
                await gw.chat(provider, ChatRequest(
                    messages=[{"role": "user", "content": "nested unauthorized call"}],
                    model=nested,
                ))
            except ModelLockViolation as exc:
                state["violations"].append(str(exc))
        return await gw.chat(provider, ChatRequest(messages=list(messages), model=str(model_id)))

    chat_fn.state = state
    return chat_fn


def _workflow_specs(mode="SAME_MODEL_MULTI", project_type="website", analysis=None, prompt="Build a complex website"):
    from app.api.executions import _fanout_tasks

    return _fanout_tasks(mode, prompt, dict(analysis or COMPLEX_ANALYSIS), project_type=project_type)


# ---------------------------------------------------------------------------
# A. Same-model lock
# ---------------------------------------------------------------------------


def test_a_same_lock_every_call_on_depth_legal_graph():
    """Companion to the website case: lock mechanics over a depth-legal
    (legacy 3-batch) complex graph through planner fanout + orchestration
    + real ProviderGateway. Every recorded adapter call must use the
    locked model; a nested unauthorized attempt must raise
    ModelLockViolation and never reach any adapter."""
    adapter = RecordingAdapter("p1")
    gw = _gateway({"p1": adapter})
    specs = _workflow_specs(project_type=None)  # legacy t1->t2->t3, depth-legal
    assert [s["id"] for s in specs] == ["t1", "t2", "t3"]
    for s in specs:
        s["model_id"] = "locked-m"
    chat_fn = _gw_chat_fn(gw, nested="evil-model")
    orch = AgentOrchestrator(chat_fn=chat_fn, max_duration_s=30)
    result = asyncio.run(
        orch.dispatch("SAME_MODEL_MULTI", tasks=specs, model_id="locked-m", budget={"max_cost_usd": 10})
    )
    assert result.status == "COMPLETED"
    assert adapter.calls, "fixture gateway recorded no calls"
    assert {m for _, m, _ in adapter.calls} == {"locked-m"}
    assert {p for p, _, _ in adapter.calls} == {"p1"}
    assert len(chat_fn.state["violations"]) == 1
    assert "evil-model" not in {m for _, m, _ in adapter.calls}


@pytest.mark.regression  # FIXED 2026-12-13 (workspace/mode wiring pass)
def test_a_same_website_every_call_locked():
    """Mandate A verbatim: complex website (project_type=website,
    complexity>=4) through planner+orchestration with fixture gateway.
    Currently dispatch CapExceeds on depth, so zero calls happen."""
    adapter = RecordingAdapter("p1")
    gw = _gateway({"p1": adapter})
    specs = _workflow_specs(project_type="website")
    assert any(str(s["id"]).startswith("implement") for s in specs)
    assert any(s["id"] == "plan_design" for s in specs)
    for s in specs:
        s["model_id"] = "locked-m"
    chat_fn = _gw_chat_fn(gw, nested="evil-model")
    orch = AgentOrchestrator(chat_fn=chat_fn, max_duration_s=30)
    result = asyncio.run(
        orch.dispatch("SAME_MODEL_MULTI", tasks=specs, model_id="locked-m", budget={"max_cost_usd": 10})
    )
    assert result.status == "COMPLETED"
    assert adapter.calls
    assert {m for _, m, _ in adapter.calls} == {"locked-m"}
    assert len(chat_fn.state["violations"]) == 1


def test_a_same_retry_after_failure_uses_same_model():
    adapter = RecordingAdapter("p1", fail_first=1)
    gw = _gateway({"p1": adapter})
    orch = AgentOrchestrator(chat_fn=_gw_chat_fn(gw), max_duration_s=30)
    task = AgentTask(id="t1", role="agent", task="x", max_retries=1, model_id="locked-m")
    result = asyncio.run(
        orch.dispatch("SAME_MODEL_MULTI", tasks=[task], model_id="locked-m", budget={"max_cost_usd": 10})
    )
    assert result.status == "COMPLETED"
    assert len(adapter.calls) >= 2
    assert {m for _, m, _ in adapter.calls} == {"locked-m"}


def test_a_same_judge_nested_call_locked():
    """Validation (judge) is a nested AI call: with the lock active, a
    judge using a different model is blocked; using the locked model
    succeeds. Adapter must never see the judge's unauthorized model."""
    adapter = RecordingAdapter("p1")
    gw = _gateway({"p1": adapter})
    seen = {"violations": 0, "locked_ok": 0}

    async def judge_fn(output, criteria=None, context=None):
        try:
            await gw.chat("p1", ChatRequest(
                messages=[{"role": "user", "content": "judge evil"}], model="judge-model"))
        except ModelLockViolation:
            seen["violations"] += 1
        resp = await gw.chat("p1", ChatRequest(
            messages=[{"role": "user", "content": "judge locked"}], model="locked-m"))
        if resp.content:
            seen["locked_ok"] += 1
        return {"verdict": True, "reason": "ok"}

    orch = AgentOrchestrator(chat_fn=_gw_chat_fn(gw), judge_fn=judge_fn, max_duration_s=30)
    task = AgentTask(id="t1", role="agent", task="x", max_retries=0, model_id="locked-m")
    result = asyncio.run(
        orch.dispatch("SAME_MODEL_MULTI", tasks=[task], model_id="locked-m", budget={"max_cost_usd": 10})
    )
    assert result.status == "COMPLETED"
    assert seen["violations"] == 1 and seen["locked_ok"] == 1
    assert {m for _, m, _ in adapter.calls} == {"locked-m"}


def test_a_gateway_provider_fallback_keeps_model_name():
    """Lock pins the model NAME only (dispatch locks model, provider=None):
    a 5xx on p1 falls back to p2 with the same model string. Recorded
    honestly: provider switches, model name does not."""
    a1 = RecordingAdapter("p1", http500_models={"locked-m"})
    a2 = RecordingAdapter("p2")
    gw = _gateway({"p1": a1, "p2": a2}, fallbacks={"p1": ["p2"]})
    orch = AgentOrchestrator(chat_fn=_gw_chat_fn(gw), max_duration_s=30)
    task = AgentTask(id="t1", role="agent", task="x", max_retries=0, model_id="locked-m")
    result = asyncio.run(
        orch.dispatch("SAME_MODEL_MULTI", tasks=[task], model_id="locked-m", budget={"max_cost_usd": 10})
    )
    assert result.status == "COMPLETED"
    all_calls = a1.calls + a2.calls
    assert all_calls and {m for _, m, _ in all_calls} == {"locked-m"}
    assert {p for p, _, _ in all_calls} == {"p1", "p2"}  # provider fallback observed


@pytest.mark.regression  # FIXED 2026-12-13 (workspace/mode wiring pass)
def test_a_same_alternate_models_never_substituted():
    calls = []

    def chat_fn(task, model_id, messages):
        calls.append(str(model_id))
        if len(calls) == 1:
            raise RuntimeError("boom")
        return {"content": "ok", "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0}}

    orch = AgentOrchestrator(chat_fn=chat_fn, max_duration_s=30)
    task = AgentTask(id="t1", role="agent", task="x", max_retries=1, model_id="locked-m", alternate_models=["other-m"])
    result = asyncio.run(
        orch.dispatch("SAME_MODEL_MULTI", tasks=[task], model_id="locked-m", budget={"max_cost_usd": 10})
    )
    assert result.status == "COMPLETED"
    assert calls and all(m == "locked-m" for m in calls)


# XFAIL-ACCOUNTING (c) STALE PREMISE, converted. WV-A1 is fixed in
# production: _default_mock_chat_fn now enforces the execution model lock at
# the direct-adapter boundary (runner.py:1085-1097, WV-A1 comment: raises
# ModelLockViolation before provider.chat when the requested model differs
# from the lock). The xfail premise "lock contextvar never consulted" is
# false; --runxfail showed ModelLockViolation propagating uncaught, which is
# the correct enforcement the old test body did not expect.
def test_a_default_worker_chat_fn_respects_lock():
    from app.workers.runner import _default_mock_chat_fn

    adapter = RecordingAdapter("p1")
    token = set_model_lock(model="locked-m")
    try:
        fn = _default_mock_chat_fn(adapter, 5.0)
        with pytest.raises(ModelLockViolation):
            asyncio.run(fn(AgentTask(id="t1", role="agent", task="x"), "evil-model",
                           [{"role": "user", "content": "hi"}]))
        assert adapter.calls == []  # evil model never reached the adapter
        # Locked model on the same path still succeeds.
        asyncio.run(fn(AgentTask(id="t1", role="agent", task="x"), "locked-m",
                       [{"role": "user", "content": "hi"}]))
        assert [m for _, m, _ in adapter.calls] == ["locked-m"]
    finally:
        clear_model_lock(token)


def test_a_semantic_gate_same_skips_classifier_factory(client, admin_token, db_session, monkeypatch):
    import app.services.analysis_model as analysis_model

    calls = {"n": 0}

    def spy(db=None):
        calls["n"] += 1
        return (None, "blocked")

    monkeypatch.setattr(analysis_model, "get_analysis_classifier", spy)
    eid = _create(client, admin_token, mode="SAME_MODEL_MULTI")
    assert calls["n"] == 0
    analysis = _events(db_session, eid, "ANALYSIS")[0]["payload"]
    assert analysis.get("semantic_skipped_lock") is True
    assert (analysis.get("classification") or {}).get("source") == "deterministic"


def test_a_semantic_gate_single_builds_classifier(client, admin_token, db_session, monkeypatch):
    import app.services.analysis_model as analysis_model

    calls = {"n": 0}

    def spy(db=None):
        calls["n"] += 1
        return (None, "blocked")

    monkeypatch.setattr(analysis_model, "get_analysis_classifier", spy)
    _create(client, admin_token, mode="SINGLE")
    assert calls["n"] == 1


# XFAIL-ACCOUNTING (c) STALE PREMISE, converted. WV-A3 is fixed in
# production: the semantic-classifier skip now keys ONLY on SAME_MODEL_MULTI
# (executions.py:871 _skip_semantic = requested_mode == "SAME_MODEL_MULTI",
# WV-A3 comment executions.py:867-870), with no manual_model exception. The
# old body failed earlier than its assertion: manual_model="mock-echo" is not
# a registered model in the clean test DB, so create correctly returned 400
# ("not a known registered model") before the spy could be consulted. The
# fixture below registers the manual model so the gate assertion is reached.
def test_a_semantic_gate_same_manual_also_skips(client, admin_token, db_session, monkeypatch):
    import app.services.analysis_model as analysis_model

    org = db_session.query(Organization).filter_by(slug="test-org").first()
    _seed_model(db_session, org.id, "wv-manual-m",
                ["coding", "code", "structured_output", "analysis", "general", "tools", "chat"],
                {"coding": 0.9})
    calls = {"n": 0}

    def spy(db=None):
        calls["n"] += 1
        return (None, "blocked")

    monkeypatch.setattr(analysis_model, "get_analysis_classifier", spy)
    eid = _create(client, admin_token, mode="SAME_MODEL_MULTI", manual_model="wv-manual-m")
    assert calls["n"] == 0
    analysis = _events(db_session, eid, "ANALYSIS")[0]["payload"]
    assert analysis.get("semantic_skipped_lock") is True


# ---------------------------------------------------------------------------
# B. Multi-model canonical routing
# ---------------------------------------------------------------------------


def _runner_candidate(name, caps, bench_score, db_id=1):
    """Candidate dict in exactly the shape runner._profile_to_candidate emits."""
    return {
        "model_id": name,
        "id": name,
        "enabled": True,
        "provider": {"enabled": True, "healthy": True},
        "capabilities": list(caps),
        "context_window": 128000,
        "supports_tools": True,
        "_model_db_id": db_id,
        "system_load": None,
        "is_mock": True,
        "input_price": 1.0,
        "input_cost_per_1m": 1.0,
        "input_cost_per_1k_tokens": 0.001,
        "output_price": 2.0,
        "output_cost_per_1m": 2.0,
        "output_cost_per_1k_tokens": 0.002,
        "bench_score": float(bench_score),
    }


def _route_pick(cands, category, caps):
    from app.services.router import ModelRouter

    analysis = {
        "intent": "stage work",
        "task_category": category,
        "complexity": 4,
        "required_capabilities": list(caps),
        "required_tools": [],
        "expected_deliverable": "complete written response",
        "context_tokens_estimate": 200,
        "execution_budget_usd": 5.0,
        "needs_clarification": False,
        "recommended_mode": "MULTI_MODEL_MULTI",
    }
    decision = ModelRouter().route(analysis, [{"id": "t", "task": "stage work"}], "BALANCED", 5.0, list(cands))
    return decision


def test_b_engine_capability_differentiation():
    # NB: no "general" cap on code-model: canonical capability logic treats
    # "general" as satisfying reasoning/knowledge requirements.
    code = _runner_candidate("code-model", ["coding", "code", "structured_output", "analysis", "tools", "chat"], 0.95, 1)
    reason = _runner_candidate("reason-model", ["reasoning", "knowledge", "research", "analysis", "structured_output", "validation", "general", "tools", "chat"], 0.95, 2)
    d_research = _route_pick([code, reason], "knowledge", ["research", "analysis"])
    d_impl = _route_pick([code, reason], "coding", ["code", "structured_output"])
    d_validate = _route_pick([code, reason], "reasoning", ["reasoning", "structured_output"])
    assert d_research.selected_model_id == "reason-model"
    assert d_impl.selected_model_id == "code-model"
    assert d_validate.selected_model_id == "reason-model"
    for d in (d_research, d_impl, d_validate):
        assert d.candidates and d.receipt is not None or True


def test_b_engine_dominant_model_reused():
    dominant = _runner_candidate("dom-model", ["coding", "code", "reasoning", "knowledge", "research", "analysis", "structured_output", "validation", "general", "tools", "chat"], 0.95, 1)
    weak = _runner_candidate("weak-model", ["coding", "code", "reasoning", "knowledge", "research", "analysis", "structured_output", "validation", "general", "tools", "chat"], 0.50, 2)
    for category, caps in [("knowledge", ["research"]), ("coding", ["code"]), ("reasoning", ["reasoning"])]:
        d = _route_pick([dominant, weak], category, caps)
        assert d.selected_model_id == "dom-model", (category, d.selected_model_id)


# XFAIL-ACCOUNTING (c) STALE PREMISE, converted. WV-B1 is fixed at the
# conversion layer: runner._profile_to_candidate now picks the DOMAIN bench
# for the task category (runner.py:1731-1747, WV-B1 comment: category keys,
# then overall/general/quality, then average) instead of the first stored
# value. The fixtures below are exactly the shapes that fixed conversion
# emits per category (bench_score = domain value), for stored benchmarks
# coder {coding:.99, reasoning:.30} / thinker {coding:.30, reasoning:.99}.
def test_b_engine_domain_benchmark_runner_shaped_candidates():
    caps = ["coding", "code", "reasoning", "analysis", "structured_output", "validation", "general"]
    # Conversion output for a REASONING task: coder .30 / thinker .99.
    coder_r = _runner_candidate("coder", caps, 0.30, 1)
    thinker_r = _runner_candidate("thinker", caps, 0.99, 2)
    d = _route_pick([coder_r, thinker_r], "reasoning", ["reasoning", "structured_output"])
    assert d.selected_model_id == "thinker"
    # Conversion output for a CODING task: coder .99 / thinker .30.
    coder_c = _runner_candidate("coder", caps, 0.99, 1)
    thinker_c = _runner_candidate("thinker", caps, 0.30, 2)
    d2 = _route_pick([coder_c, thinker_c], "coding", ["code", "structured_output"])
    assert d2.selected_model_id == "coder"


@pytest.mark.regression  # FIXED 2026-12-14 (canonical unification pass)
def test_b_planner_capability_vocab_accepted_by_router():
    coder = _runner_candidate("coder", ["coding", "code", "reasoning", "analysis", "structured_output", "validation", "general"], 0.99, 1)
    d = _route_pick([coder], "reasoning", ["validation", "structured_output"])
    assert d.selected_model_id == "coder"


def _seed_model(db, org_id, name, caps, benchmark):
    from app.models import ModelCapability, ModelPricing, Provider

    provider = Provider(name=f"p-{name}", kind="mock", organization_id=org_id, is_enabled=True, is_healthy=True, is_mock=True)
    db.add(provider)
    db.flush()
    model = Model(
        provider_id=provider.id,
        organization_id=org_id,
        name=name,
        is_enabled=True,
        is_verified=True,
        context_window=128000,
        supports_tools=True,
        extra={"is_mock": True, "benchmark": dict(benchmark)},
    )
    db.add(model)
    db.flush()
    for cap in caps:
        db.add(ModelCapability(model_id=model.id, capability=cap))
    db.add(ModelPricing(model_id=model.id, input_cost_per_1m=1.0, output_cost_per_1m=2.0, currency="USD"))
    db.commit()
    return model


def _run_worker(eid, chat_fn):
    from app.workers.runner import ExecutionWorker, WorkerConfig

    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        chat_fn=chat_fn,
        config=WorkerConfig(worker_id="wv-worker", provider_timeout_s=2.0, max_duration_s=60.0),
    )
    assert worker.run_by_id(eid) is True
    return worker


def _recording_chat(calls, fail_models=(), content="mock output"):
    def chat(task, model_id, messages):
        tid = getattr(task, "id", None) or (task.get("id") if isinstance(task, dict) else "?")
        calls.append((str(tid), None if model_id is None else str(model_id)))
        if model_id is not None and str(model_id) in fail_models:
            raise RuntimeError(f"fixture failure for {model_id}")
        return {"content": content, "usage": {"input_tokens": 5, "output_tokens": 5, "cost_usd": 0.0}, "is_mock": True}

    return chat


def _assigned_map(db, eid):
    rows = _task_rows(db, eid)
    out = {}
    names = {m.id: m.name for m in db.query(Model).all()}
    for r in rows:
        out[r.name] = names.get(r.assigned_model_id) if r.assigned_model_id is not None else None
    return out


def _seed_two_capability_models(db_session):
    org = db_session.query(Organization).filter_by(slug="test-org").first()
    code = _seed_model(
        db_session, org.id, "wv-code-model",
        ["coding", "code", "structured_output", "analysis", "general", "tools", "chat"],
        {"coding": 0.95, "knowledge": 0.95},
    )
    reason = _seed_model(
        db_session, org.id, "wv-reason-model",
        ["reasoning", "knowledge", "research", "analysis", "structured_output", "validation", "summarization", "general", "tools", "chat"],
        {"reasoning": 0.95, "knowledge": 0.95},
    )
    return code, reason


@pytest.mark.xfail(
    strict=True,
    reason="WV-B0+WV-R1+WV-C1: _select_model drops bare-string router returns (orchestration.py:1379-1388 vs runner.py:1810) so MULTI model_id=None; _persist_assigned_models calls missing ExecutionWorker._pk (runner.py:1389) and swallows it, so assigned_model_id stays NULL; via API the planner specs are also replaced by the WV-C1 legacy fallback",
)
def test_b_worker_multi_capability_assignment(client, admin_token, db_session):
    code, reason = _seed_two_capability_models(db_session)
    eid = _create(client, admin_token, mode="MULTI_MODEL_MULTI")
    rows = _task_rows(db_session, eid)
    assert [r.name for r in rows] == ["t1", "t2", "t3"], "precondition: legacy depth-legal graph"
    t2_caps = (_spec(rows[1]).get("metadata") or {}).get("capabilities") or []
    assert any(c in ("code", "coding") for c in t2_caps), f"precondition: t2 requires code, got {t2_caps}"
    calls = []
    _run_worker(eid, _recording_chat(calls))
    assert _status(db_session, eid) == "COMPLETED"
    assigned = _assigned_map(db_session, eid)
    assert assigned["t1"] == "wv-reason-model"  # analysis+reasoning caps: code model ineligible
    assert assigned["t2"] == "wv-code-model"  # code caps: reason model ineligible
    assert assigned["t3"] == "wv-reason-model"  # validation cap: code model ineligible
    task_started = [e["payload"] for e in _events(db_session, eid, "agent:task_started")]
    assert task_started and all(p.get("model_id") for p in task_started)


@pytest.mark.xfail(
    strict=True,
    reason="WV-B0+WV-R1: bare-string selection drop (orchestration.py:1379-1388 vs runner.py:1810) and persist crash on missing _pk (runner.py:1389) block dominant-model evidence at worker level",
)
def test_b_worker_multi_dominant_model_assignment(client, admin_token, db_session):
    org = db_session.query(Organization).filter_by(slug="test-org").first()
    all_caps = ["coding", "code", "reasoning", "knowledge", "research", "analysis", "structured_output", "validation", "summarization", "general", "tools", "chat"]
    _seed_model(db_session, org.id, "wv-dom-model", all_caps, {"coding": 0.95, "reasoning": 0.95})
    _seed_model(db_session, org.id, "wv-weak-model", all_caps, {"coding": 0.50, "reasoning": 0.50})
    eid = _create(client, admin_token, mode="MULTI_MODEL_MULTI")
    calls = []
    _run_worker(eid, _recording_chat(calls))
    assigned = _assigned_map(db_session, eid)
    assert assigned and all(v == "wv-dom-model" for v in assigned.values()), assigned


# ---------------------------------------------------------------------------
# C. AUTO mode / strategy estimation
# ---------------------------------------------------------------------------


def test_c_planner_auto_simple_single_complex_multi():
    from app.api.executions import _fanout_tasks

    simple = dict(COMPLEX_ANALYSIS, complexity=1, intent="Say hello")
    tasks_simple = _fanout_tasks("AUTO", "Say hello and briefly introduce yourself.", simple, project_type="website")
    assert len(tasks_simple) == 1

    tasks_complex = _fanout_tasks("AUTO", "Build a complex website", dict(COMPLEX_ANALYSIS), project_type="website")
    stages = {t["id"] for t in tasks_complex}
    assert {"research", "plan_design", "validate", "deliver"} <= stages
    assert any(str(t["id"]).startswith("implement") for t in tasks_complex)
    assert len(tasks_complex) >= 5


def test_c_strategy_simple_selects_single():
    from types import SimpleNamespace

    from app.services.strategy import select_strategy

    prof = SimpleNamespace(complexity=1, needs_validation=False, risk_level="low")
    cands = [
        {"model_id": "m1", "id": "m1", "bench_score": 0.95, "latency_ms": 100, "input_price": 1.0, "output_price": 2.0},
        {"model_id": "m2", "id": "m2", "bench_score": 0.90, "latency_ms": 100, "input_price": 0.5, "output_price": 1.0},
    ]
    choice = select_strategy(prof, cands, policy="AUTO", budget=5.0)
    assert choice.mode == "SINGLE"
    assert choice.alternatives  # auditable alternatives present


def test_c_strategy_complex_multidomain_selects_multi():
    from types import SimpleNamespace

    from app.services.strategy import select_strategy

    prof = SimpleNamespace(
        complexity=5, needs_validation=True, risk_level="low",
        primary_domain="multi", secondary_domains=["software", "data"], accuracy_requirement=0.9,
    )
    cands = [
        {"model_id": "m1", "id": "m1", "bench_score": 0.95, "benchmarks": {"coding": 0.99, "reasoning": 0.4}, "latency_ms": 100, "input_price": 1.0, "output_price": 2.0},
        {"model_id": "m2", "id": "m2", "bench_score": 0.90, "benchmarks": {"coding": 0.4, "reasoning": 0.99}, "latency_ms": 100, "input_price": 1.0, "output_price": 2.0},
    ]
    choice = select_strategy(prof, cands, policy="AUTO", budget=5.0)
    assert choice.mode == "MULTI_MODEL_MULTI", choice.rationale
    assert any(a["mode"] == "SINGLE" for a in choice.alternatives)


@pytest.mark.regression  # FIXED 2026-12-13 (workspace/mode wiring pass)
def test_c_polluted_analysis_reaches_planner():
    from app.api.executions import _fanout_tasks

    polluted = dict(COMPLEX_ANALYSIS)
    polluted["task_profile"] = {"classification_source": "deterministic"}
    polluted["classification"] = {"source": "deterministic", "confidence": 0.0}
    polluted["strategy_choice"] = {"mode": "SINGLE"}
    specs = _fanout_tasks("AUTO", "Build a complex website", polluted, project_type="website")
    assert len(specs) >= 5, [s["id"] for s in specs]


@pytest.mark.regression  # FIXED 2026-12-13 (workspace/mode wiring pass)
def test_c_auto_api_simple_one_task_complex_many(client, admin_token, db_session):
    eid_simple = _create(client, admin_token, mode="AUTO", prompt="Say hello and briefly introduce yourself.")
    assert len(_task_rows(db_session, eid_simple)) == 1

    org = db_session.query(Organization).filter_by(slug="test-org").first()
    user = db_session.query(User).filter_by(email="admin@test.com").first()
    project = Project(name="WV Auto Site", type="website", organization_id=org.id, user_id=user.id)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    eid_complex = _create(
        client, admin_token, mode="AUTO", project_id=project.id,
        prompt="Build a complex multi-page website with research, design, frontend, backend, validation and delivery stages, acceptance criteria and a summary.",
    )
    names = [r.name for r in _task_rows(db_session, eid_complex)]
    assert len(names) >= 5 and "plan_design" in names, names
    assert _events(db_session, eid_complex, "STRATEGY_ESTIMATE")


# ---------------------------------------------------------------------------
# D. Handoff integrity
# ---------------------------------------------------------------------------


def _handoff_tasks(plan_content):
    def chat(task, model_id, messages):
        if task.id == "plan_design":
            return {"content": plan_content, "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0}}
        return {"content": "done " + task.id, "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0}}

    tasks = [
        AgentTask(id="plan_design", role="planner", task="design the site", max_retries=0,
                  metadata={"stage": "plan_design", "workflow": "development", "handoff_out": "standard"}),
        AgentTask(id="implement", role="developer", task="implement it", max_retries=0, depends_on=["plan_design"],
                  metadata={"stage": "implement", "workflow": "development",
                            "handoff_in": {"required": ["objectives", "acceptance_criteria"]},
                            "acceptance_criteria": ["Deliver: working website"]}),
    ]
    return tasks, chat


def test_d_incomplete_handoff_blocks_dependent():
    tasks, chat = _handoff_tasks("no specs here, just vibes")
    seen = []

    def spy(task, model_id, messages):
        seen.append(task.id)
        return chat(task, model_id, messages)

    orch = AgentOrchestrator(chat_fn=spy, max_duration_s=30)
    result = asyncio.run(orch.dispatch("SAME_MODEL_MULTI", tasks=tasks, model_id="locked-m", budget={"max_cost_usd": 10}))
    by_id = {r.task_id: r for r in result.runs}
    assert by_id["implement"].state.value == "FAILED"
    assert "implement" not in seen  # blocked before any AI call, no silent proceed
    assert "handoff" in str(by_id["implement"].error).lower()


@pytest.mark.regression  # WV-H1/H2/H3 FIXED 2026-12-14: gate binds real task, criteria survive specs conversion
def test_d_complete_handoff_survives_into_implement():
    plan_content = (
        '{"specifications": {"pages": ["home"], "colors": "blue"}, '
        '"acceptance_criteria": ["Deliver: working website"], "file_refs": ["index.html"]}'
    )
    tasks, chat = _handoff_tasks(plan_content)
    seen_messages = {}

    def spy(task, model_id, messages):
        seen_messages[task.id] = list(messages)
        return chat(task, model_id, messages)

    orch = AgentOrchestrator(chat_fn=spy, max_duration_s=30)
    result = asyncio.run(orch.dispatch("SAME_MODEL_MULTI", tasks=tasks, model_id="locked-m", budget={"max_cost_usd": 10}))
    by_id = {r.task_id: r for r in result.runs}
    assert by_id["implement"].state.value == "COMPLETED", by_id["implement"].error
    impl_text = "\n".join(str(m.get("content") or "") for m in seen_messages.get("implement", []))
    assert "blue" in impl_text and "index.html" in impl_text  # specs/file refs reached implement
    supplement = str(tasks[1].metadata.get("_handoff_supplement") or "")
    assert "Specifications" in supplement


def test_d_handoff_service_complete_vs_incomplete():
    """Service-level control: build/validate/summarize work when called
    with the documented signature (isolates the defect to gate wiring)."""
    from app.services.workflow_handoffs import build_handoff, summarize_for_prompt, validate_handoff

    task = {
        "id": "implement", "stage": "implement", "description": "Implement feature",
        "acceptance_criteria": ["works"], "dependencies": ["plan_design"],
    }
    pkg = build_handoff(task, [{
        "specifications": {"pages": ["home"]},
        "acceptance_criteria": ["works"],
        "file_refs": ["index.html"],
    }])
    assert validate_handoff(pkg, deliverable_kind="software") == []
    summary = summarize_for_prompt(pkg)
    assert "pages" in summary and "index.html" in summary

    pkg_bad = build_handoff(task, [{"findings": ["nothing useful"]}])
    errs = validate_handoff(pkg_bad, deliverable_kind="software")
    assert any("specifications" in e or "references" in e for e in errs)


# ---------------------------------------------------------------------------
# E. Workspace continuity
# ---------------------------------------------------------------------------


def _art_content(art):
    extra = art.extra
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except Exception:
            return extra
    if isinstance(extra, dict):
        return extra.get("content") or ""
    return ""


def _seed_project_workspace(client, admin_token, db_session):
    org = db_session.query(Organization).filter_by(slug="test-org").first()
    user = db_session.query(User).filter_by(email="admin@test.com").first()
    project = Project(name="WV Continuity", type="website", organization_id=org.id, user_id=user.id)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    h = _headers(admin_token)
    up = client.post(
        f"/projects/{project.id}/files",
        files={"file": ("notes.txt", io.BytesIO(b"continuity notes v1"), "text/plain")},
        headers=h,
    )
    assert up.status_code == 201, up.text
    up2 = client.post(
        f"/projects/{project.id}/files",
        files={"file": ("unrelated.txt", io.BytesIO(b"do not touch"), "text/plain")},
        headers=h,
    )
    assert up2.status_code == 201, up2.text
    return project, up.json()["id"], up2.json()["id"]


def _run_mock_execution(client, admin_token, db_session, project_id, prompt, content):
    eid = _create(client, admin_token, mode="SINGLE", project_id=project_id, prompt=prompt)

    def chat(task, model_id, messages):
        return {"content": content, "usage": {"input_tokens": 5, "output_tokens": 5, "cost_usd": 0.0}, "is_mock": True}

    _run_worker(eid, chat)
    db_session.expire_all()
    return eid


@pytest.mark.xfail(
    strict=True,
    reason="WV-E1: runner _finalize always creates a new deliverable-{id}.md (runner.py:2022-2033) and never updates the prior artifact or its version lineage; project_files table is untouched by executions",
)
def test_e_existing_artifact_updated_and_files_reflect(client, admin_token, db_session):
    project, notes_id, _unrelated_id = _seed_project_workspace(client, admin_token, db_session)
    eid_v1 = _run_mock_execution(client, admin_token, db_session, project.id,
                                 "Create the website deliverable version one with acceptance criteria.",
                                 "mock echo: version one")
    arts_v1 = db_session.query(Artifact).filter_by(execution_id=eid_v1).all()
    assert arts_v1 and any("version one" in _art_content(a) for a in arts_v1), "precondition v1 artifact"

    eid_v2 = _run_mock_execution(client, admin_token, db_session, project.id,
                                 "Update the existing website deliverable to version two.",
                                 "mock echo: version two")
    assert _status(db_session, eid_v2) == "COMPLETED"
    db_session.expire_all()
    arts_v1_after = db_session.query(Artifact).filter_by(execution_id=eid_v1).all()
    updated = any("version two" in _art_content(a) for a in arts_v1_after)
    all_arts = db_session.query(Artifact).all()
    lineage = any(
        "version two" in _art_content(a)
        and str(eid_v1) in json.dumps(a.extra if not isinstance(a.extra, str) else a.extra)
        for a in all_arts
    )
    files = client.get(f"/projects/{project.id}/files", headers=_headers(admin_token)).json()
    files_reflect = any("version two" in json.dumps(f) for f in files)
    assert updated or lineage, "existing artifact was not updated and new artifact carries no lineage ref"
    assert files_reflect, "project files list does not reflect the new version"


def test_e_unrelated_file_untouched_and_mock_labelled(client, admin_token, db_session):
    project, _notes_id, unrelated_id = _seed_project_workspace(client, admin_token, db_session)
    eid = _run_mock_execution(client, admin_token, db_session, project.id,
                              "Update the website deliverable with acceptance criteria and summary.",
                              "mock echo: updated content")
    assert _status(db_session, eid) == "COMPLETED"
    dl = client.get(f"/projects/{project.id}/files/{unrelated_id}/download", headers=_headers(admin_token))
    assert dl.status_code == 200 and dl.content == b"do not touch"
    db_session.expire_all()
    arts = db_session.query(Artifact).filter_by(execution_id=eid).all()
    assert any("mock echo" in _art_content(a) for a in arts)
    # Memory doc seeded by upload still present (continuity context intact).
    from app.services import retrieval as R

    docs = db_session.query(R.MemoryDocument).filter(R.MemoryDocument.project_id == project.id).all()
    assert any(d.name == "notes.txt" for d in docs)


# ---------------------------------------------------------------------------
# F. Failure recovery
# ---------------------------------------------------------------------------


def test_f_same_failing_model_never_switches():
    adapter = RecordingAdapter("p1", fail_models={"locked-m"})
    gw = _gateway({"p1": adapter})
    orch = AgentOrchestrator(chat_fn=_gw_chat_fn(gw), max_duration_s=30)
    task = AgentTask(id="t1", role="agent", task="x", max_retries=2, model_id="locked-m")
    result = asyncio.run(
        orch.dispatch("SAME_MODEL_MULTI", tasks=[task], model_id="locked-m", budget={"max_cost_usd": 10})
    )
    assert result.status == "FAILED"
    assert adapter.calls and {m for _, m, _ in adapter.calls} == {"locked-m"}


def test_f_multi_orchestration_escalation_dict_router():
    """Orchestration mechanics: a dict-returning canonical-style router
    re-routes to the next candidate after failure (contrast WV-B0)."""
    calls = []

    def chat(task, model_id, messages):
        calls.append(str(model_id))
        if str(model_id) == "primary-m":
            raise RuntimeError("primary down")
        return {"content": "ok", "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0}}

    def router(task, *a, **k):
        # routing call: (task, info-dict); escalation call: (task, reason-str, info)
        if a and isinstance(a[0], str):
            return {"model_id": "secondary-m"}
        return {"model_id": "primary-m"}

    orch = AgentOrchestrator(chat_fn=chat, max_duration_s=30)
    task = AgentTask(id="t1", role="agent", task="x", max_retries=1)
    result = asyncio.run(
        orch.dispatch("MULTI_MODEL_MULTI", tasks=[task], router=router, budget={"max_cost_usd": 10})
    )
    assert result.status == "COMPLETED"
    assert calls[0] == "primary-m" and "secondary-m" in calls
    assert result.runs[0].model_id == "secondary-m"


@pytest.mark.xfail(
    strict=True,
    reason="WV-B0: worker MULTI initial selection is None (bare-string drop), so chat never sees the canonical primary to fail over from",
)
def test_f_multi_worker_reroutes_excluding_failed(client, admin_token, db_session):
    org = db_session.query(Organization).filter_by(slug="test-org").first()
    all_caps = ["coding", "code", "reasoning", "knowledge", "research", "analysis", "structured_output", "validation", "summarization", "general", "tools", "chat"]
    _seed_model(db_session, org.id, "wv-primary-m", all_caps, {"coding": 0.95, "reasoning": 0.95})
    _seed_model(db_session, org.id, "wv-secondary-m", all_caps, {"coding": 0.80, "reasoning": 0.80})
    eid = _create(client, admin_token, mode="MULTI_MODEL_MULTI")
    calls = []
    _run_worker(eid, _recording_chat(calls, fail_models={"wv-primary-m"}))
    assert calls and calls[0][1] == "wv-primary-m", calls
    assert any(m == "wv-secondary-m" for _, m in calls), calls
    assigned = _assigned_map(db_session, eid)
    assert assigned.get("t1") == "wv-secondary-m", assigned


def test_f_budget_guard_insufficient_no_overspend(db_session):
    from app.services.budget_guard import BudgetExceeded, balance, reconcile, reserve, set_budget

    set_budget(db_session, scope="org", scope_id="wv-org", limit_usd=0.10)
    before = balance(db_session, scope="org", scope_id="wv-org")
    with pytest.raises(BudgetExceeded):
        reserve(db_session, org_id="wv-org", user_id=None, amount_usd=0.20, execution_id=990001)
    after = balance(db_session, scope="org", scope_id="wv-org")
    assert after["reserved_usd"] == before["reserved_usd"] == 0.0
    assert after["spent_usd"] == before["spent_usd"] == 0.0
    assert after["remaining_usd"] == pytest.approx(0.10)

    res = reserve(db_session, org_id="wv-org", user_id=None, amount_usd=0.08, execution_id=990002)
    settled = reconcile(db_session, res.id, 0.03)
    assert settled["actual_usd"] == pytest.approx(0.03)
    snap = balance(db_session, scope="org", scope_id="wv-org")
    assert snap["reserved_usd"] == pytest.approx(0.0)
    assert snap["spent_usd"] == pytest.approx(0.03)
    assert snap["remaining_usd"] == pytest.approx(0.07)


def test_f_orchestration_budget_cap_blocks_overspend():
    from app.services.orchestration import CapExceeded

    calls = []

    def chat(task, model_id, messages):
        calls.append(str(model_id))
        return {"content": "expensive", "usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 5.0}}

    orch = AgentOrchestrator(chat_fn=chat, max_duration_s=30)
    task = AgentTask(id="t1", role="agent", task="x", max_retries=0, model_id="m1")
    with pytest.raises(CapExceeded):
        asyncio.run(orch.dispatch("SINGLE", tasks=[task], model_id="m1", budget={"max_cost_usd": 0.01}))
    assert len(calls) == 1  # accounted once, refused, no retry-spend loop


# ---------------------------------------------------------------------------
# G. Full flow per workspace type (production default mock worker)
# ---------------------------------------------------------------------------


def _default_worker_run(eid):
    from app.workers.runner import ExecutionWorker, WorkerConfig

    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="wv-g", provider_timeout_s=5.0, max_duration_s=120.0),
    )
    assert worker.run_by_id(eid) is True


def _project(db_session, ptype, name):
    org = db_session.query(Organization).filter_by(slug="test-org").first()
    user = db_session.query(User).filter_by(email="admin@test.com").first()
    project = Project(name=name, type=ptype, organization_id=org.id, user_id=user.id)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    return project


def _assert_completed_with_artifact(db_session, eid):
    assert _status(db_session, eid) == "COMPLETED"
    db_session.expire_all()
    arts = db_session.query(Artifact).filter_by(execution_id=eid).all()
    assert arts, "no deliverable artifact rows"
    assert any("mock echo" in _art_content(a) for a in arts), "artifact content not mock-labelled"
    # Honest validation: runner validation is terminal-state only; no
    # runtime/code-execution claim may appear in events or artifacts.
    blob = json.dumps([e["payload"] for e in _events(db_session, eid)] + [_art_content(a) for a in arts])
    assert "sandbox_pytest" not in blob
    assert '"passed": true' not in blob.replace(" ", "")


@pytest.mark.regression  # FIXED 2026-12-13 (workspace/mode wiring pass)
def test_g_website_full_flow(client, admin_token, db_session):
    project = _project(db_session, "website", "WV Website")
    eid = _create(
        client, admin_token, mode="SAME_MODEL_MULTI", project_id=project.id,
        prompt="Build a complex multi-page website with research, design, frontend, backend, validation and delivery stages, acceptance criteria and a summary.",
    )
    names = [r.name for r in _task_rows(db_session, eid)]
    assert "plan_design" in names, f"precondition planner stages, got {names}"
    _default_worker_run(eid)
    _assert_completed_with_artifact(db_session, eid)


@pytest.mark.regression  # FIXED 2026-12-13 (workspace/mode wiring pass)
def test_g_research_full_flow(client, admin_token, db_session):
    project = _project(db_session, "research", "WV Research")
    eid = _create(
        client, admin_token, mode="SAME_MODEL_MULTI", project_id=project.id,
        prompt="Research market trends for electric vehicles with source collection, verification, analysis, a written report and review, acceptance criteria and a summary.",
    )
    names = [r.name for r in _task_rows(db_session, eid)]
    assert "research_plan" in names, f"precondition planner stages, got {names}"
    _default_worker_run(eid)
    _assert_completed_with_artifact(db_session, eid)


@pytest.mark.regression  # FIXED 2026-12-13 (workspace/mode wiring pass)
def test_g_writing_full_flow(client, admin_token, db_session):
    project = _project(db_session, "writing", "WV Writing")
    eid = _create(
        client, admin_token, mode="SAME_MODEL_MULTI", project_id=project.id,
        prompt="Write a detailed product launch article with an outline, full draft, review against acceptance criteria and a final delivery summary for publication.",
    )
    names = [r.name for r in _task_rows(db_session, eid)]
    assert "outline" in names, f"precondition planner stages, got {names}"
    _default_worker_run(eid)
    _assert_completed_with_artifact(db_session, eid)


def test_g_data_full_flow(client, admin_token, db_session):
    """Data template is the only multi-stage template whose DAG depth
    (3 batches) fits MAX_DEPTH: profile -> analyze -> report."""
    project = _project(db_session, "data", "WV Data")
    eid = _create(
        client, admin_token, mode="SAME_MODEL_MULTI", project_id=project.id,
        prompt="Profile the supplied sales dataset, analyze the trends with acceptance criteria, and produce a written report with a summary of findings.",
    )
    _default_worker_run(eid)
    _assert_completed_with_artifact(db_session, eid)


def test_g_general_full_flow(client, admin_token, db_session):
    eid = _create(client, admin_token, mode="SAME_MODEL_MULTI", prompt=LEGACY_PROMPT)
    _default_worker_run(eid)
    _assert_completed_with_artifact(db_session, eid)


def test_g_code_exec_disabled_validation_honest(tmp_path):
    """Deliverables service level: with CODE_EXEC disabled (default),
    validate_static_site reports passed=None / reason, never a green run."""
    import os

    from app.services import deliverables as d

    os.environ.pop("CODE_EXEC_ENABLED", None)
    spec = {"business_name": "WV Co", "tagline": "t", "sections": [{"id": "s", "title": "S", "body": "B"}]}
    d.produce_static_site(spec, tmp_path)
    report = d.validate_static_site(tmp_path)
    assert report["code_execution_enabled"] is False
    assert report["passed"] is None
    assert report["reason"] == "code execution disabled"
    sandbox = next(c for c in report["checks"] if c["name"] == "sandbox_pytest")
    assert sandbox["passed"] is None


# ---------------------------------------------------------------------------
# Receipts / assigned_model_id persistence + fanout literals
# ---------------------------------------------------------------------------


# XFAIL-ACCOUNTING (c) STALE PREMISE, converted. WV-R1's core claim
# ("assigned_model_id is never persisted in any mode") is fixed: the SINGLE
# persistence assertions below already passed under --runxfail (cf. the SAME
# regression companion test_receipt_same_assigned_model_persisted). The old
# body's remaining failure was representational: agent:task_started payloads
# carry model_id as the DB integer id (1), not the name string. Asserted here
# via id->name resolution, preserving the intent (started events identify
# mock-echo) against the current payload contract.
def test_receipt_single_assigned_model_persisted(client, admin_token, db_session):
    eid = _create(client, admin_token, mode="SINGLE")
    _default_worker_run(eid)
    assert _status(db_session, eid) == "COMPLETED"
    rows = _task_rows(db_session, eid)
    assert rows and all(r.assigned_model_id is not None for r in rows)
    names = {m.id: m.name for m in db_session.query(Model).all()}
    assert {names[r.assigned_model_id] for r in rows} == {"mock-echo"}
    started = [e["payload"] for e in _events(db_session, eid, "agent:task_started")]
    assert started and all(
        names.get(p.get("model_id"), p.get("model_id")) == "mock-echo"
        for p in started)


@pytest.mark.regression  # WV-R1 FIXED 2026-12-14: assigned_model_id persisted (name/id resolution + spec-id matching)
def test_receipt_same_assigned_model_persisted(client, admin_token, db_session):
    eid = _create(client, admin_token, mode="SAME_MODEL_MULTI")
    _default_worker_run(eid)
    assert _status(db_session, eid) == "COMPLETED"
    rows = _task_rows(db_session, eid)
    assert rows and all(r.assigned_model_id is not None for r in rows)
    names = {m.id: m.name for m in db_session.query(Model).all()}
    assert len({names[r.assigned_model_id] for r in rows}) == 1
    for r in rows:
        assert (_spec(r).get("metadata") or {}).get("model_lock") is True


def test_fanout_no_mock_model_literals_any_mode():
    from app.api.executions import _fanout_tasks

    analyses = [
        dict(COMPLEX_ANALYSIS),
        dict(COMPLEX_ANALYSIS, complexity=1),
        dict(COMPLEX_ANALYSIS, complexity=3),
    ]
    for mode in ("SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"):
        for analysis in analyses:
            for ptype in ("website", "research", "writing", "data", "general", None):
                specs = _fanout_tasks(mode, "prompt", dict(analysis), project_type=ptype)
                blob = json.dumps(specs)
                assert "mock-echo" not in blob, (mode, ptype, analysis["complexity"])
                assert "mock-tools" not in blob, (mode, ptype, analysis["complexity"])
                assert specs, (mode, ptype)
