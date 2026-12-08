from __future__ import annotations

import asyncio

import pytest

from app.services.benchmarks import (
    BENCHMARK_CATEGORIES,
    _default_suites,
    BenchmarkCase,
    BenchmarkEngine,
    compare_strategies,
    split_cases,
    held_out_split,
    cases_for_partition,
    _partition_of,
    register_benchmark_schedule,
    list_benchmark_schedules,
    compute_next_due,
    next_due,
    BenchmarkScheduler,
)


def test_difficulty_coverage_per_category():
    suites = _default_suites()
    for cat in BENCHMARK_CATEGORIES:
        assert cat in suites, cat
        diffs = {c.difficulty for c in suites[cat]}
        assert {"easy", "medium", "hard"} <= diffs, (cat, diffs)


def test_case_has_required_fields():
    suites = _default_suites()
    for cat in BENCHMARK_CATEGORIES:
        for c in suites[cat]:
            assert c.id
            assert c.category == cat
            assert c.difficulty in {"easy", "medium", "hard"}
            assert c.task
            assert c.evaluation_spec is not None
            assert isinstance(c.max_tokens, int) and c.max_tokens > 0
            assert c.source == "built-in"


def test_split_determinism():
    cases = list(_default_suites()["math"])
    a_cal, a_eval = split_cases(cases, seed=7)
    b_cal, b_eval = split_cases(cases, seed=7)
    assert [c.id for c in a_cal] == [c.id for c in b_cal]
    assert [c.id for c in a_eval] == [c.id for c in b_eval]


def test_split_ratio_default():
    # aggregate over all suites should be roughly 70/30
    all_cases = [c for s in _default_suites().values() for c in s]
    cal, ev = split_cases(all_cases, seed=1)
    total = len(all_cases)
    assert 0.5 <= len(cal) / total <= 0.85


def test_calibration_isolation_partition_filter():
    cases = list(_default_suites()["math"])
    cal, ev = split_cases(cases, seed=3)
    cal_ids = {c.id for c in cal}
    for c in cases:
        part = _partition_of(c.id, 3, 0.7)
        if part == "calibration":
            assert c.id in cal_ids
        else:
            assert c.id not in cal_ids


def test_held_out_split():
    cases = list(_default_suites()["math"])
    parts = held_out_split(cases, seed=5)
    assert set(parts.keys()) == {"calibration", "eval"}
    assert len(parts["calibration"]) + len(parts["eval"]) == len(cases)


def test_partition_filter_engine():
    from app.services.providers.base import ChatRequest, ChatResponse, ProviderAdapter, ProviderModel
    from app.services.providers.gateway import ProviderGateway

    class FakeAdapter(ProviderAdapter):
        is_mock = False

        async def list_models(self):
            return [ProviderModel(id="m1")]

        async def chat(self, request: ChatRequest) -> ChatResponse:
            return ChatResponse(content="4", input_tokens=1, output_tokens=1, latency_ms=1.0)

        async def health_check(self):
            return True

    gateway = ProviderGateway(adapters={"p1": FakeAdapter()}, configs={"p1": {"type": "mock", "enabled": True}})
    engine = BenchmarkEngine(gateway=gateway, benchmark_version="1.0", max_cost_usd=10.0)
    cases = list(_default_suites()["math"])
    cal, _ = split_cases(cases, seed=9)
    # replace suite with these cases
    engine._suites = {"math": tuple(cases)}
    report = asyncio.run(engine.run("p1", "m1", categories=["math"], partition="calibration", split_seed=9, max_tokens=10))
    assert len(report.results) == len(cal)
    assert all(r.case_id in {c.id for c in cal} for r in report.results)


def test_comparison_includes_failures():
    cases = [BenchmarkCase("c1", "math", "What is 2+2?", "4", "exact", difficulty="easy")]

    async def chat_fn(case):
        return {"output": "wrong", "usage": {"input_tokens": 1, "output_tokens": 1}, "is_mock": True}

    report = asyncio.run(compare_strategies(cases, strategies=["s1"], chat_fns={"s1": chat_fn}))
    assert report["cases_count"] == 1
    assert len(report["results"]) == 1
    assert report["results"][0]["failed"] is True
    assert report["results"][0]["success"] is False
    assert report["is_mock"] is True


def test_comparison_metrics_shape():
    cases = [BenchmarkCase("c1", "math", "What is 2+2?", "4", "exact", difficulty="easy")]

    async def chat_fn(case):
        return {"output": "4", "usage": {"input_tokens": 2, "output_tokens": 3, "cached_tokens": 1}, "is_mock": True, "latency_ms": 5.0, "ttft_ms": 1.0, "cost_usd": 0.001, "cost_estimated": True, "retries": 1, "escalations": 0, "tool_calls": []}

    report = asyncio.run(compare_strategies(cases, strategies=["a", "b"], chat_fns=[chat_fn, chat_fn]))
    assert "table" in report
    assert len(report["table"]) == 2
    b = report["by_strategy"]["a"]
    for key in ("success_rate", "quality", "tokens_in", "tokens_out", "tokens_cached", "cost_usd", "cost_estimated", "ttft_ms", "latency_ms", "retries", "escalations", "failures", "tool_use", "n"):
        assert key in b
    assert b["n"] == 1


def test_mock_guard_production_results(client, admin_token, db_session):
    # reuse helper pattern
    from app.models import Organization, Provider, Model, ModelCapability, ModelPricing, User

    user = db_session.query(User).filter(User.email == "admin@test.com").first()
    org = db_session.query(Organization).filter(Organization.id == user.organization_id).first()
    provider = Provider(name="MockBenchProvider2", kind="mock", is_mock=True, is_enabled=True, is_healthy=True, organization_id=org.id)
    db_session.add(provider)
    db_session.flush()
    model = Model(provider_id=provider.id, organization_id=org.id, name="mock-echo2", is_enabled=True, supports_tools=True, extra={"capabilities": ["chat", "tools"]})
    db_session.add(model)
    db_session.flush()
    db_session.add(ModelCapability(model_id=model.id, capability="chat"))
    db_session.add(ModelPricing(model_id=model.id, input_cost_per_1m=1.0, output_cost_per_1m=2.0))
    db_session.commit()

    r = client.post("/benchmarks/run", json={"suite_id": "default", "model_ids": [model.id], "budget_cap": 5.0, "categories": ["math"]}, headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200, r.text
    run_id = r.json()["id"]
    from app.services.benchmarks import production_results
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        assert production_results(db, run_id=run_id, include_mock=False) == []
        assert len(production_results(db, run_id=run_id, include_mock=True)) > 0
    finally:
        db.close()


def test_budget_abort_comparison():
    cases = [BenchmarkCase("c1", "math", "What is 2+2?", "4", "exact", difficulty="easy")]

    async def chat_fn(case):
        return {"output": "4", "usage": {"input_tokens": 1, "output_tokens": 1}, "cost_usd": 10.0, "is_mock": True}

    report = asyncio.run(compare_strategies(cases, strategies=["s1"], chat_fns={"s1": chat_fn}, budget_cap=0.0))
    assert report["budget_exhausted"] is True
    assert report["results"] == []
    assert report["by_strategy"]["s1"]["budget_exhausted"] is True


def test_reproducibility_same_seed():
    cases = list(_default_suites()["math"])

    async def chat_fn(case):
        return {"output": "391" if "17 * 23" in case["task"] else "1031", "usage": {"input_tokens": 1, "output_tokens": 1}, "is_mock": True}

    r1 = asyncio.run(compare_strategies(cases, strategies=["s1"], chat_fns={"s1": chat_fn}, seed=11))
    r2 = asyncio.run(compare_strategies(cases, strategies=["s1"], chat_fns={"s1": chat_fn}, seed=11))
    assert r1["cases_count"] == r2["cases_count"]
    assert r1["by_strategy"]["s1"]["success_rate"] == r2["by_strategy"]["s1"]["success_rate"]
    assert [x["success"] for x in r1["results"]] == [x["success"] for x in r2["results"]]


def test_scheduling_config():
    register_benchmark_schedule("suite-1", "hourly", budget_cap=5.0, enabled=True)
    scheds = list_benchmark_schedules()
    assert len(scheds) >= 1
    s = scheds[-1]
    assert s.suite_id == "suite-1" or str(s.suite_id) == "suite-1"
    from datetime import datetime, timezone

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    nd = compute_next_due("hourly", now=now)
    assert nd > now
    nd2 = next_due(s, now=now)
    assert nd2 > now
    # scheduler helper
    sch = BenchmarkScheduler()
    assert isinstance(sch.list(), list)


def test_next_due_variants():
    from datetime import datetime, timezone

    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert compute_next_due("daily", now=now) == now + __import__("datetime").timedelta(days=1)
    assert compute_next_due("@hourly", now=now) == now + __import__("datetime").timedelta(hours=1)
    assert compute_next_due("every 5 minutes", now=now) == now + __import__("datetime").timedelta(minutes=5)
    assert compute_next_due("*/15 * * * *", now=now) == now + __import__("datetime").timedelta(minutes=15)
