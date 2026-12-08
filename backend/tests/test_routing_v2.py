"""Routing v2: measured history, strategies, policies, manual override, hook safety."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    Base,
    BenchmarkCase,
    BenchmarkResult,
    BenchmarkRun,
    BenchmarkSuite,
    Execution,
    ExecutionStatus,
    Model,
    OptimizationProfile,
    Organization,
    Provider,
    RoutingDecision,
    RoutingPolicy,
    UsageRecord,
)
from app.services.analyzer import TaskAnalysis, TaskAnalyzer
from app.services.history import HistoryStore
from app.services.policy import RoutingStrategy, resolve_strategy
from app.services.router import ManualModelRejected, ModelRouter, routing_weights


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def analysis(category: str = "coding", **overrides) -> TaskAnalysis:
    data = {
        "intent": "compare and implement several approaches",
        "task_category": category,
        "complexity": 3,
        "required_capabilities": [],
        "required_tools": [],
        "expected_deliverable": "a complete answer",
        "context_tokens_estimate": 100,
        "execution_budget_usd": 10.0,
        "recommended_mode": "SINGLE",
    }
    data.update(overrides)
    return TaskAnalysis.model_validate(data)


def candidates() -> list[dict]:
    return [
        {
            "id": "cheap", "name": "cheap", "bench_score": 0.70, "cost": 0.05,
            "latency_ms": 900, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
        {
            "id": "strong", "name": "strong", "bench_score": 0.95, "cost": 0.40,
            "latency_ms": 250, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
        {
            "id": "fast", "name": "fast", "bench_score": 0.85, "cost": 0.30,
            "latency_ms": 40, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
        {
            "id": "weak", "name": "weak", "bench_score": 0.30, "cost": 0.01,
            "latency_ms": 10, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
    ]


# ---- history gate --------------------------------------------------------- #


def test_history_gate_blocks_below_min_samples():
    rows = [
        {
            "model_id": "m1", "task_category": "coding", "passed": True,
            "latency_ms": 100, "cost_usd": 0.1,
        }
        for _ in range(4)
    ]
    result = HistoryStore().observe("m1", "coding", records=rows, min_samples=5)
    assert result.stats is None
    assert "insufficient history" in result.reason
    assert result.sufficient is False


def test_history_gate_passes_at_min_samples_and_computes_measured_means():
    rows = [
        {
            "model_id": "m1", "task_category": "coding", "passed": i < 4,
            "latency_ms": 100 * (i + 1), "cost_usd": 0.2,
        }
        for i in range(5)
    ]
    result = HistoryStore().observe("m1", "coding", records=rows, min_samples=5)
    assert result.stats is not None
    assert result.reason == ""
    assert result.stats.n_samples == 5
    assert result.stats.success_rate == pytest.approx(0.8)
    assert result.stats.avg_latency_ms == pytest.approx(300.0)
    assert result.stats.avg_cost_usd == pytest.approx(0.2)


def test_history_reads_measured_rows_from_sqlalchemy_session(db):
    org = Organization(name="org", slug="org")
    db.add(org)
    db.flush()
    provider = Provider(name="p", organization_id=org.id, is_enabled=True, is_healthy=True)
    db.add(provider)
    db.flush()
    model = Model(name="m1", provider_id=provider.id, organization_id=org.id, is_enabled=True)
    db.add(model)
    db.flush()
    suite = BenchmarkSuite(name="coding", category="coding", organization_id=org.id)
    db.add(suite)
    db.flush()
    case = BenchmarkCase(suite_id=suite.id, prompt="write python code")
    db.add(case)
    execution = Execution(
        organization_id=org.id, prompt="Write python code and compare two approaches",
        status=ExecutionStatus.COMPLETED,
    )
    db.add(execution)
    db.flush()
    run = BenchmarkRun(
        suite_id=suite.id, model_id=model.id, status="completed", summary={"measured": True}
    )
    db.add(run)
    db.flush()
    for i in range(5):
        db.add(
            BenchmarkResult(
                run_id=run.id, case_id=case.id, score=0.8, passed=(i < 4),
                latency_ms=100 * (i + 1), cost_estimate=0.1,
            )
        )
    for i in range(5):
        db.add(
            UsageRecord(
                organization_id=org.id, execution_id=execution.id, model_id=model.id,
                unit="chat", input_tokens=100, output_tokens=50, cost_estimate=0.2,
            )
        )
    db.commit()

    result = HistoryStore().observe("m1", "coding", session=db, min_samples=5)
    assert result.stats is not None, result.reason
    assert result.stats.n_samples == 10
    # 4 of 5 benchmark rows passed; usage rows carry no success signal.
    assert result.stats.success_rate == pytest.approx(0.8)
    # Only benchmark rows carry latency — no zero-fill for usage rows.
    assert result.stats.avg_latency_ms == pytest.approx(300.0)
    # (5 * 0.1 + 5 * 0.2) / 10
    assert result.stats.avg_cost_usd == pytest.approx(0.15)


def test_history_missing_metrics_stay_none_not_invented():
    rows = [
        {"model_id": "m1", "task_category": "coding", "passed": True}
        for _ in range(5)
    ]
    stats = HistoryStore().observe("m1", "coding", records=rows, min_samples=5).stats
    assert stats is not None
    assert stats.success_rate == 1.0
    assert stats.avg_latency_ms is None
    assert stats.avg_cost_usd is None


def test_history_reads_execution_status_and_measured_duration(db):
    org = Organization(name="org", slug="org")
    db.add(org)
    db.flush()
    provider = Provider(name="p", organization_id=org.id)
    db.add(provider)
    db.flush()
    model = Model(name="m1", provider_id=provider.id, organization_id=org.id)
    db.add(model)
    db.flush()
    start = datetime.now(timezone.utc)
    for i in range(5):
        execution = Execution(
            organization_id=org.id, prompt="Write python code comparing two approaches",
            status=ExecutionStatus.COMPLETED if i < 4 else ExecutionStatus.FAILED,
            started_at=start, finished_at=start + timedelta(seconds=i + 1),
        )
        db.add(execution)
        db.flush()
        db.add(
            RoutingDecision(
                execution_id=execution.id, selected_model_id=model.id,
                profile=OptimizationProfile.BALANCED,
            )
        )
    db.commit()

    stats = HistoryStore().observe("m1", "coding", session=db, min_samples=5).stats
    assert stats is not None
    assert stats.n_samples == 5
    assert stats.success_rate == pytest.approx(0.8)
    assert stats.avg_latency_ms == pytest.approx(3000.0)
    assert stats.avg_cost_usd is None


def test_history_tolerates_alternative_table_and_column_names(db):
    db.execute(
        text(
            "CREATE TABLE usage (model TEXT, task_category TEXT, passed INTEGER, "
            "latency_ms REAL, cost_usd REAL)"
        )
    )
    for i in range(5):
        db.execute(
            text(
                "INSERT INTO usage (model, task_category, passed, latency_ms, cost_usd) "
                "VALUES (:model, :category, :passed, :latency, :cost)"
            ),
            {
                "model": "alt-model", "category": "coding", "passed": 1,
                "latency": 100 + i, "cost": 0.25,
            },
        )
    db.commit()
    stats = HistoryStore().observe("alt-model", "coding", session=db, min_samples=5).stats
    assert stats is not None
    assert stats.n_samples == 5
    assert stats.success_rate == 1.0
    assert stats.avg_latency_ms == pytest.approx(102.0)
    assert stats.avg_cost_usd == pytest.approx(0.25)


# ---- weights / strategies -------------------------------------------------- #


def test_weights_are_configurable_via_environment(monkeypatch):
    env = {
        "ROUTER_W_BENCH": "0.7", "ROUTER_W_OBSERVED": "0.1",
        "ROUTER_W_COST": "0.1", "ROUTER_W_LAT": "0.1",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert routing_weights() == {
        "bench": 0.7, "observed": 0.1, "cost": 0.1, "latency": 0.1,
    }
    decision = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="AUTOMATIC")
    assert decision.score_breakdown[decision.selected_model_id]["weights"]["bench"] == 0.7
    monkeypatch.delenv("ROUTER_W_BENCH")
    assert routing_weights()["bench"] == 0.4
    other = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="AUTOMATIC")
    assert other.score_breakdown[other.selected_model_id]["total"] != decision.score_breakdown[
        decision.selected_model_id
    ]["total"]


def test_explicit_weights_override_environment():
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(),
        strategy="AUTOMATIC", weights={"bench": 0.1, "observed": 0.1, "cost": 0.7, "latency": 0.1},
    )
    weights = decision.score_breakdown[decision.selected_model_id]["weights"]
    assert weights == {"bench": 0.1, "observed": 0.1, "cost": 0.7, "latency": 0.1}


def test_strategy_rankings_quality_efficiency_fastest():
    quality = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="MAX_QUALITY")
    efficient = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="MAX_EFFICIENCY")
    fastest = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="FASTEST")
    assert quality.selected_model_id == "strong"
    assert efficient.selected_model_id == "cheap"
    assert fastest.selected_model_id == "fast"


def test_legacy_profile_path_preserved():
    decision = ModelRouter.route(analysis(), None, "ECONOMY", None, candidates())
    assert decision.selected_model_id == "cheap"
    assert decision.strategy_source == "profile"
    assert decision.score_breakdown == {}
    assert all(item.observed_score is None for item in decision.candidates)


# ---- manual override ------------------------------------------------------- #


def test_manual_unknown_model_rejected_with_400_and_reasons():
    with pytest.raises(ManualModelRejected) as exc:
        ModelRouter.route(
            analysis(), None, "BALANCED", None, candidates(),
            strategy="MANUAL", manual_model_id="ghost",
        )
    assert exc.value.status_code == 400
    assert exc.value.reasons
    assert "not found" in exc.value.reasons[0]


def test_manual_model_failing_hard_filter_rejected_no_substitution():
    cands = candidates()
    cands.append(
        {
            "id": "notool", "name": "notool", "bench_score": 0.95, "cost": 0.01,
            "latency_ms": 10, "capabilities": [], "context_window": 16000,
            "supports_tools": False,
        }
    )
    needs_tools = analysis(required_tools=["web_search"], required_capabilities=["tools"])
    with pytest.raises(ManualModelRejected) as exc:
        ModelRouter.route(
            needs_tools, None, "BALANCED", None, cands,
            strategy="MANUAL", manual_model_id="notool",
        )
    assert any("tool" in reason for reason in exc.value.reasons)


def test_manual_valid_model_passes_through_even_below_benchmark_threshold():
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(),
        strategy="MANUAL", manual_model_id="weak",
    )
    assert decision.selected_model_id == "weak"
    assert decision.eligible == ["weak"]
    assert decision.score_breakdown["weak"]["manual"] is True
    assert "no automatic substitution" in decision.rationale


# ---- policy precedence ----------------------------------------------------- #


def test_org_policy_override_order(db):
    db.add(
        RoutingPolicy(
            organization_id=1, name="MAX_QUALITY", profile=OptimizationProfile.QUALITY,
            is_active=True, is_default=True,
        )
    )
    db.commit()

    user = resolve_strategy("FASTEST", db_session=db, organization_id=1)
    org = resolve_strategy(db_session=db, organization_id=1)
    default = resolve_strategy(db_session=db, organization_id=999)
    assert (user.strategy, user.source) == (RoutingStrategy.FASTEST, "user")
    assert (org.strategy, org.source) == (RoutingStrategy.MAX_QUALITY, "organization")
    assert (default.strategy, default.source) == (RoutingStrategy.AUTOMATIC, "default")

    row = resolve_strategy(org_policy_row={"name": "MAX_EFFICIENCY"})
    assert row.strategy == RoutingStrategy.MAX_EFFICIENCY
    assert row.source == "organization"

    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(), db_session=db, organization_id=1
    )
    assert decision.strategy == RoutingStrategy.MAX_QUALITY
    assert decision.strategy_source == "organization"
    assert decision.selected_model_id == "strong"


# ---- analyzer hook safety -------------------------------------------------- #


def test_hook_cannot_weaken_capabilities_or_flags():
    prompt = (
        "Please read the file and run the tests, then write a detailed python script that "
        "analyzes the data and compares multiple approaches step by step with full constraints."
    )
    base = TaskAnalyzer().analyze(prompt)
    assert base.complexity >= 4

    def weakening_hook(_prompt, _ctx):
        return {
            "complexity": 1,
            "required_capabilities": [],
            "capabilities": [],
            "required_tools": [],
            "needs_research": False,
            "needs_tools": False,
            "needs_multimodal": False,
            "decomposable": False,
        }

    result = TaskAnalyzer().analyze(prompt, cheap_model_hook=weakening_hook)
    assert set(base.required_capabilities) <= set(result.required_capabilities)
    assert set(base.required_tools) <= set(result.required_tools)
    assert result.complexity >= base.complexity
    for flag in ("needs_research", "needs_tools", "needs_multimodal", "decomposable"):
        assert getattr(result, flag) >= getattr(base, flag)

    def additive_hook(_prompt, _ctx):
        return {"required_capabilities": ["vision", "research"], "required_tools": ["web_search"]}

    added = TaskAnalyzer().analyze(prompt, cheap_model_hook=additive_hook)
    assert {"vision", "research"} <= set(added.required_capabilities)
    assert "web_search" in added.required_tools
    assert added.needs_multimodal is True and added.needs_research is True


def test_hook_not_called_for_simple_prompts():
    calls = []

    def hook(_prompt, _ctx):
        calls.append(1)
        return {"task_category": "math"}

    result = TaskAnalyzer().analyze("hello there", cheap_model_hook=hook)
    assert calls == []
    assert result.classification_source == "deterministic"
    assert result.classification_tokens_estimate == 0
    assert result.classification_cost_usd == 0.0


def test_classification_cost_is_zero_deterministic_and_uses_reported_hook_usage():
    prompt = (
        "Please read the file and run the tests, then write a detailed python script that "
        "analyzes the data and compares multiple approaches step by step with full constraints."
    )
    deterministic = TaskAnalyzer().analyze(prompt)
    assert deterministic.classification_tokens_estimate == 0
    assert deterministic.classification_cost_usd == 0.0
    assert deterministic.classification_source == "deterministic"

    assisted = TaskAnalyzer().analyze(
        prompt,
        cheap_model_hook=lambda _p, _c: {"tokens": 123, "cost_usd": 0.05},
    )
    assert assisted.classification_source == "model-assisted"
    assert assisted.classification_tokens_estimate == 123
    assert assisted.classification_cost_usd == 0.05


# ---- rationale / history fallback ----------------------------------------- #


def test_rationale_and_breakdown_are_complete():
    observed = {
        "strong": {
            "success_rate": 0.9, "avg_latency_ms": 200.0, "avg_cost_usd": 0.35,
            "n_samples": 12,
        },
        "cheap": {"n_samples": 1},  # insufficient
    }
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(),
        strategy="AUTOMATIC", observed_stats=observed,
    )
    assert decision.strategy == RoutingStrategy.AUTOMATIC
    assert decision.strategy_source == "user"
    assert decision.rationale == decision.explanation_human_readable
    assert decision.eligible == [item.model_id for item in decision.candidates]
    assert set(decision.eligible) <= set(decision.score_breakdown)
    assert all(decision.score_breakdown[mid]["eligible"] for mid in decision.eligible)
    assert any(not entry["eligible"] for entry in decision.score_breakdown.values())
    assert any("below" in entry["reason"] for entry in decision.rejected)
    for key in decision.eligible:
        entry = decision.score_breakdown[key]
        for required in ("weights", "bench", "observed_component", "history_status", "total"):
            assert required in entry, (key, required)
    assert "insufficient history" in decision.observed_history["cheap"]["reason"]
    assert "observed" in decision.rationale.lower()


def test_insufficient_history_falls_back_to_benchmark_only():
    observed = {
        candidate["id"]: {"n_samples": 2}
        for candidate in candidates()
    }
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(),
        strategy="AUTOMATIC", observed_stats=observed,
    )
    for item in decision.candidates:
        breakdown = decision.score_breakdown[item.model_id]
        assert breakdown["observed_success_rate"] is None
        assert breakdown["observed_component"] == pytest.approx(item.bench_score)
        assert item.observed_score == pytest.approx(item.bench_score)
        assert "insufficient history" in breakdown["history_status"]
    assert "bench" in decision.rationale.lower()
