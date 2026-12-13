"""Real-time system load: pure scoring, DB snapshots, ranking/router/eligibility wiring."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.model_profile import ModelProfile
from app.services.system_load import (
    compute_load_score,
    enrich_profiles,
    global_counts,
    latency_inflation,
    load_config,
    snapshot_from_db,
)


def _profile(model_id, name="m", **overrides):
    values = dict(
        model_id=model_id,
        name=name,
        display_name=name,
        provider_id=1,
        provider_name="provider-a",
        status="active",
        enabled=True,
        healthy=True,
        capabilities={"chat"},
        modalities=set(),
        context_window=128000,
        max_output=4096,
        supports_tools=True,
        supports_streaming=True,
        supports_structured=True,
        input_cost=10.0,
        output_cost=30.0,
        cached_cost=None,
        pricing_verified_at=None,
        benchmark={"code": 0.8},
        benchmark_samples={"code": 50},
        extra={},
    )
    values.update(overrides)
    return ModelProfile(**values)


def _snap(**overrides):
    snap = {
        "model_id": 1,
        "provider_id": 1,
        "in_flight": 0,
        "queued": 0,
        "provider_in_flight": 0,
        "recent_rpm": 0,
        "rate_limited": None,
        "quota_remaining": None,
        "circuit_state": None,
    }
    snap.update(overrides)
    return snap


def _seeded(db_session):
    from app.models import Execution, ExecutionStatus, ExecutionTask, Model, Provider

    provider = Provider(name="load-provider", kind="openai-compatible", is_enabled=True, is_healthy=True)
    db_session.add(provider)
    db_session.flush()
    m1 = Model(provider_id=provider.id, name="load-m1", is_enabled=True, is_verified=True, context_window=128000)
    m2 = Model(provider_id=provider.id, name="load-m2", is_enabled=True, is_verified=True, context_window=128000)
    db_session.add_all([m1, m2])
    db_session.flush()
    ex = Execution(status=ExecutionStatus.RUNNING, prompt="load test")
    db_session.add(ex)
    db_session.flush()
    # m1: 3 running + 2 queued + 1 completed (must not count)
    for i in range(3):
        db_session.add(ExecutionTask(execution_id=ex.id, status=ExecutionStatus.RUNNING, assigned_model_id=m1.id, name=f"r{i}"))
    for i in range(2):
        db_session.add(ExecutionTask(execution_id=ex.id, status=ExecutionStatus.QUEUED, assigned_model_id=m1.id, name=f"q{i}"))
    db_session.add(ExecutionTask(execution_id=ex.id, status=ExecutionStatus.COMPLETED, assigned_model_id=m1.id, name="done"))
    # m2: 1 running
    db_session.add(ExecutionTask(execution_id=ex.id, status=ExecutionStatus.RUNNING, assigned_model_id=m2.id, name="solo"))
    db_session.commit()
    return provider, m1, m2, ex


# --------------------------------------------------------------------------- #
# Pure scoring
# --------------------------------------------------------------------------- #


def test_load_score_idle_is_one():
    assert compute_load_score(_snap()) == 1.0


def test_load_score_unknown_is_none():
    assert compute_load_score(None) is None
    assert compute_load_score("nope") is None  # type: ignore[arg-type]


def test_load_score_at_per_model_cap_is_zero():
    cfg = load_config()
    cap = int(cfg["max_inflight_per_model"])
    assert compute_load_score(_snap(in_flight=cap, provider_in_flight=cap)) == 0.0


def test_load_score_is_monotonic_and_bottleneck_wins():
    low = compute_load_score(_snap(in_flight=2, provider_in_flight=2))
    high = compute_load_score(_snap(in_flight=10, provider_in_flight=10))
    assert low is not None and high is not None and low > high
    # RPM bottleneck alone saturates even with an empty queue.
    assert compute_load_score(_snap(recent_rpm=10_000)) == 0.0


def test_load_score_queued_counts_half():
    at_cap = compute_load_score(_snap(queued=40, provider_in_flight=0))
    assert at_cap == 0.0  # 0.5 * 40 queued == default cap 20


def test_load_score_explicit_exhaustion_signals():
    assert compute_load_score(_snap(rate_limited=True)) == 0.0
    assert compute_load_score(_snap(quota_remaining=0)) == 0.0
    assert compute_load_score(_snap(circuit_state="open")) == 0.0
    half = compute_load_score(_snap(circuit_state="half_open"))
    assert half is not None and half <= 0.3


def test_latency_inflation_bounds():
    assert latency_inflation(None) == 1.0
    assert latency_inflation(1.0) == 1.0
    assert latency_inflation(0.0) == 3.0
    assert latency_inflation(0.5) == pytest.approx(2.0)


def test_load_disabled_via_env(monkeypatch):
    monkeypatch.setenv("SKEPT_LOAD_ENABLED", "false")
    assert compute_load_score(_snap(in_flight=5)) is None


# --------------------------------------------------------------------------- #
# DB snapshots
# --------------------------------------------------------------------------- #


def test_snapshot_counts_live_tasks_only(db_session):
    _provider, m1, m2, _ex = _seeded(db_session)
    snaps = snapshot_from_db(db_session, [m1.id, m2.id])
    assert snaps[m1.id]["in_flight"] == 3
    assert snaps[m1.id]["queued"] == 2
    assert snaps[m2.id]["in_flight"] == 1
    # Provider total spans both models of the same provider.
    assert snaps[m1.id]["provider_in_flight"] == 4
    assert snaps[m1.id]["load_score"] is not None
    assert snaps[m1.id]["saturated"] is False


def test_snapshot_recent_rpm_window(db_session):
    _provider, m1, _m2, ex = _seeded(db_session)
    from app.services.feedback import _ensure_table, model_outcomes

    _ensure_table(db_session)
    now = datetime.now(timezone.utc)
    for _ in range(3):
        db_session.execute(
            model_outcomes.insert().values(
                model_id=m1.id, execution_id=ex.id, domain="coding", success=True,
                cost=0.01, latency_ms=100, retries=0, provider_error=False, created_at=now,
            )
        )
    db_session.execute(
        model_outcomes.insert().values(
            model_id=m1.id, execution_id=ex.id, domain="coding", success=True,
            cost=0.01, latency_ms=100, retries=0, provider_error=False,
            created_at=now - timedelta(hours=2),
        )
    )
    db_session.commit()
    snaps = snapshot_from_db(db_session, [m1.id])
    assert snaps[m1.id]["recent_rpm"] == 3  # stale row outside the window


def test_snapshot_fail_soft_on_bad_session():
    class _Bad:
        def execute(self, *a, **k):
            raise RuntimeError("boom")

    assert snapshot_from_db(_Bad()) == {}
    assert snapshot_from_db(None) == {}


def test_global_counts(db_session):
    _seeded(db_session)
    counts = global_counts(db_session)
    assert counts["running_executions"] == 1
    assert counts["in_flight_tasks"] == 4
    assert counts["queued_tasks"] == 2


def test_enrich_profiles_attaches_snapshot(db_session):
    _provider, m1, m2, _ex = _seeded(db_session)
    profiles = [_profile(m1.id, "load-m1"), _profile(m2.id, "load-m2")]
    enriched = enrich_profiles(profiles, db_session)
    assert enriched[0].extra["system_load"]["in_flight"] == 3
    assert enriched[1].extra["system_load"]["in_flight"] == 1


# --------------------------------------------------------------------------- #
# Ranking integration
# --------------------------------------------------------------------------- #


def test_ranking_loaded_twin_ranks_below_free_twin():
    from app.services.ranking import rank

    busy = _profile(
        1, "busy",
        extra={"system_load": {**_snap(model_id=1), "in_flight": 18, "provider_in_flight": 18, "load_score": 0.1, "saturated": False}},
    )
    free = _profile(2, "free")
    ranked = rank([busy, free], task_domain="code", policy="BALANCED")
    assert [c.model_id for c in ranked] == [2, 1]
    busy_c = ranked[1]
    assert busy_c.components["load_score"] == pytest.approx(0.1)
    assert busy_c.components["load_in_flight"] == 18
    assert busy_c.components["load_latency_inflation"] > 2.0
    assert any("real-time load" in a for a in busy_c.assumptions)


def test_ranking_without_snapshot_unchanged():
    from app.services.ranking import rank

    a = _profile(1, "a")
    b = _profile(2, "b")
    ranked = rank([a, b], task_domain="code", policy="BALANCED")
    assert [c.model_id for c in ranked] == [1, 2]  # deterministic id tiebreak
    assert ranked[0].components["load_score"] is None
    assert ranked[0].components["load_latency_inflation"] == 1.0


# --------------------------------------------------------------------------- #
# Eligibility integration
# --------------------------------------------------------------------------- #


def test_eligibility_rejects_saturated_and_rate_limited():
    from app.services.eligibility import filter_eligible

    saturated = _profile(1, "sat", extra={"system_load": {**_snap(model_id=1), "in_flight": 25, "saturated": True, "load_score": 0.0}})
    eligible, rejected = filter_eligible([saturated])
    assert eligible == []
    assert any("saturated" in r for rej in rejected for r in rej.reasons)

    limited = _profile(2, "lim", extra={"system_load": {**_snap(model_id=2), "rate_limited": True}})
    eligible, rejected = filter_eligible([limited])
    assert eligible == []
    assert any("rate limited" in r for rej in rejected for r in rej.reasons)

    plain = _profile(3, "plain")
    eligible, rejected = filter_eligible([plain])
    assert [p.model_id for p in eligible] == [3] and rejected == []


# --------------------------------------------------------------------------- #
# Router integration (production dispatch path)
# --------------------------------------------------------------------------- #


def _router_candidates():
    base = {
        "capabilities": ["chat"],
        "context_window": 128000,
        "bench_score": 0.8,
        "latency_ms": 500.0,
        "input_cost_per_1m": 1.0,
        "output_cost_per_1m": 2.0,
    }
    busy = {
        **base,
        "model_id": "busy",
        "system_load": {**_snap(model_id=1), "in_flight": 20, "provider_in_flight": 20, "load_score": 0.0, "saturated": True},
    }
    free = {**base, "model_id": "free", "system_load": {**_snap(model_id=2), "load_score": 1.0}}
    return [busy, free]


def _analysis():
    return {
        "intent": "x",
        "task_category": "general",
        "required_capabilities": [],
        "context_tokens_estimate": 10,
        "complexity": 1,
        "expected_deliverable": "y",
        "execution_budget_usd": 10.0,
    }


def test_router_diverts_from_saturated_model():
    from app.services.router import ModelRouter

    decision = ModelRouter().route(_analysis(), [], "BALANCED", None, _router_candidates(), strategy="BALANCED")
    assert decision.selected_model_id == "free"
    bd = decision.score_breakdown or {}
    assert bd["busy"]["load_score"] == 0.0
    assert bd["busy"]["load_saturated"] is True
    assert bd["busy"]["load_latency_inflation"] == pytest.approx(3.0)


def test_router_fastest_picks_less_loaded_identical_latency():
    from app.services.router import ModelRouter

    decision = ModelRouter().route(_analysis(), [], "BALANCED", None, _router_candidates(), strategy="FASTEST")
    assert decision.selected_model_id == "free"


def test_router_manual_never_substituted_for_load():
    from app.services.router import ModelRouter

    decision = ModelRouter().route(
        _analysis(), [], "BALANCED", None, _router_candidates(),
        strategy="MANUAL", manual_model_id="busy",
    )
    assert decision.selected_model_id == "busy"
    bd = decision.score_breakdown or {}
    assert bd["busy"]["load_saturated"] is True  # annotated, not substituted


def test_router_without_load_evidence_tiebreak_unchanged():
    from app.services.router import ModelRouter

    cands = [
        {"model_id": "a1", "capabilities": ["chat"], "context_window": 128000, "bench_score": 0.8, "latency_ms": 500.0},
        {"model_id": "a2", "capabilities": ["chat"], "context_window": 128000, "bench_score": 0.8, "latency_ms": 500.0},
    ]
    decision = ModelRouter().route(_analysis(), [], "BALANCED", None, cands, strategy="BALANCED")
    assert decision.selected_model_id == "a1"


def test_router_load_via_candidate_rate_limited_signal():
    from app.services.router import ModelRouter

    cands = _router_candidates()
    cands[0] = {**cands[0], "rate_limit_remaining": 0}
    decision = ModelRouter().route(_analysis(), [], "BALANCED", None, cands, strategy="BALANCED")
    assert decision.selected_model_id == "free"
    reasons = " ".join(r.get("reason", "") for r in decision.rejected)
    assert "rate limited" in reasons


# --------------------------------------------------------------------------- #
# Ops endpoint + dispatch candidates
# --------------------------------------------------------------------------- #


def test_ops_system_load_endpoint(client, db_session, admin_token):
    _seeded(db_session)
    # V4-008: operational load data requires an authenticated admin.
    # (admin_token fixture logged in via this shared client — clear cookies
    # to simulate an unauthenticated call.)
    client.cookies.clear()
    assert client.get("/system-load").status_code in (401, 403)
    resp = client.get(
        "/system-load", headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["enabled"] is True
    assert body["in_flight_tasks"] == 4
    models = {m["model_id"]: m for m in body["models"]}
    busy = max(models.values(), key=lambda m: m["in_flight"])
    assert busy["in_flight"] == 3
    assert body["providers"] and body["providers"][0]["in_flight"] == 4


def test_routing_candidates_carry_snapshot(db_session):
    from app.api.executions import _routing_candidates

    _provider, m1, _m2, _ex = _seeded(db_session)
    cands = _routing_candidates(db_session)
    by_name = {c["model_id"]: c for c in cands}
    assert by_name["load-m1"]["system_load"]["in_flight"] == 3
    assert by_name["load-m2"]["system_load"]["in_flight"] == 1
