"""Re-verification probes for the routing-unification fixes (audit-only).

Predecessor catalogue: ``audit/ROUTING_UNIFICATION_AUDIT.md`` (RU-01..RU-27).
This suite re-verifies the fixes claimed for RU-21/RU-16/RU-18/RU-19 and
RU-05/RU-07 (+ the ranking half of RU-03), the ``/intelligence/rankings``
router-labelling endpoint, and hunts for defects introduced by those fixes.

Convention: every test PASSES against current production code.  ``test_ruXX_*``
tests for claimed fixes pin the fixed behaviour; ``test_newdefect_*`` and
``test_still_open_*`` tests pin the *current* (defective) behaviour so a future
fix makes them fail loudly and forces a deliberate update of
``audit/ROUTING_REVERIFICATION.md``.
"""

from __future__ import annotations

import inspect
import random
from pathlib import Path

import pytest

from app.api import executions as executions_api
from app.api import intelligence as intelligence_api
from app.services.analyzer import EntitlementTier, ExecutionMode, TaskAnalysis
from app.services.eligibility import filter_eligible
from app.services.model_profile import ModelProfile
from app.services.policy import RoutingStrategy, resolve_strategy
from app.services.ranking import default_weights, rank
from app.services.router import (
    ModelRouter,
    _canonical_capability,
    _estimate_cost,
    _hard_filter_reasons,
    _normalize_candidate,
    _price_per_1k,
    routing_weights,
)

POLICIES = ("BALANCED", "MAX_QUALITY", "MAX_EFFICIENCY", "FASTEST")
LEGACY_PROFILE = {
    "BALANCED": "BALANCED",
    "MAX_QUALITY": "QUALITY",
    "MAX_EFFICIENCY": "ECONOMY",
    "FASTEST": "SPEED",
}
_ENV_KEYS = [
    "ROUTER_W_QUALITY", "ROUTER_W_TASK_FIT", "ROUTER_W_COST", "ROUTER_W_SPEED",
    "ROUTER_W_RELIABILITY", "ROUTER_W_AVAILABILITY",
    "ROUTER_W_BENCH", "ROUTER_W_OBSERVED", "ROUTER_W_LAT",
    "MAX_EFFICIENCY_QUALITY_THRESHOLD", "ROUTER_MIN_SAMPLES",
]


@pytest.fixture(autouse=True)
def _isolate_router_env(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


# --------------------------------------------------------------------------- #
# Identical-evidence fixture builders (mirrors the predecessor probe)
# --------------------------------------------------------------------------- #

def _spec(mid, name, bench, in_c, out_c, lat, succ=0.9, load=None):
    return dict(mid=mid, name=name, bench=bench, in_c=in_c, out_c=out_c,
                lat=lat, succ=succ, load=load)


def _load_snap(load_score):
    saturated = load_score == 0.0
    return {
        "load_score": load_score,
        "in_flight": 20 if saturated else 0,
        "queued": 0,
        "provider_in_flight": 20 if saturated else 0,
        "recent_rpm": 0,
        "saturated": saturated,
        "rate_limited": False,
        "quota_remaining": None,
        "circuit_state": None,
    }


def _profiles(specs):
    out = []
    for s in specs:
        extra = {}
        if s["load"] is not None:
            extra["system_load"] = _load_snap(s["load"])
        out.append(ModelProfile(
            model_id=s["mid"], name=s["name"], display_name=s["name"],
            provider_id=1, provider_name="provider-a", status="active",
            enabled=True, healthy=True, capabilities={"coding"},
            modalities={"text"}, context_window=128000, max_output=4096,
            supports_tools=True, supports_streaming=True,
            supports_structured=True, input_cost=s["in_c"],
            output_cost=s["out_c"], benchmark={"coding": s["bench"]},
            extra=extra,
        ))
    return out


def _candidates(specs, **over):
    out = []
    for s in specs:
        cand = dict(
            model_id=s["name"], id=s["name"], name=s["name"], enabled=True,
            provider={"enabled": True, "healthy": True},
            capabilities=["coding"], context_window=128000,
            supports_tools=True, bench_score=s["bench"],
            benchmarks={"coding": s["bench"]}, latency_ms=s["lat"],
            success_rate=s["succ"],
            input_cost_per_million=s["in_c"],
            output_cost_per_million=s["out_c"],
        )
        cand.update(over)
        if s["load"] is not None:
            cand["system_load"] = _load_snap(s["load"])
        out.append(cand)
    return out


def _history(specs, overrides=None):
    hist = {s["mid"]: {"n": 30, "confidence": 1.0,
                       "decayed_success": s["succ"],
                       "p95_latency_ms": s["lat"],
                       "avg_latency_ms": s["lat"]} for s in specs}
    for mid, extra in (overrides or {}).items():
        hist[mid].update(extra)
    return hist


def _observed(specs, overrides=None):
    obs = {s["name"]: {"success_rate": s["succ"],
                       "avg_latency_ms": s["lat"],
                       "n_samples": 30} for s in specs}
    for name, extra in (overrides or {}).items():
        obs[name].update(extra)
    return obs


def _analysis(**overrides):
    data = dict(
        intent="implement and compare several approaches",
        task_category="coding", complexity=3,
        required_capabilities=["coding"], required_tools=[],
        expected_deliverable="a complete answer",
        context_tokens_estimate=2000, execution_budget_usd=10.0,
        recommended_mode="SINGLE",
    )
    data.update(overrides)
    return TaskAnalysis.model_validate(data)


def _ranked(specs, policy, history="same"):
    hist = _history(specs) if history == "same" else history
    return rank(_profiles(specs), task_domain="coding", policy=policy,
                history=hist, input_tokens=2000, expected_output_tokens=768)


def _rank_top(specs, policy, history="same"):
    ranked = _ranked(specs, policy, history)
    return ranked[0].name if ranked else None


def _route_top(specs, policy, observed="same", profile="BALANCED", **route_kw):
    kw = dict(route_kw)
    if observed == "same":
        kw.setdefault("observed_stats", _observed(specs))
    elif observed is not None:
        kw["observed_stats"] = observed
    try:
        decision = ModelRouter.route(
            _analysis(), None, profile, None, _candidates(specs),
            strategy=policy, **kw)
    except ValueError:
        return "ERR:no-eligible"
    return decision.selected_model_id


def _route_legacy_top(specs, policy):
    try:
        decision = ModelRouter.route(
            _analysis(), None, LEGACY_PROFILE[policy], None, _candidates(specs))
    except ValueError:
        return "ERR:no-eligible"
    return decision.selected_model_id


HAND_SCENARIOS = {
    "tradeoff3": [
        _spec(1, "m1", 0.9, 10, 30, 500), _spec(2, "m2", 0.6, 1, 4, 100),
        _spec(3, "m3", 0.75, 5, 15, 250)],
    "cheap_vs_strong": [
        _spec(1, "cheap", 0.62, 1, 2, 500), _spec(2, "strong", 0.95, 2, 4, 600)],
    "fast_vs_quality": [
        _spec(1, "fastweak", 0.62, 5, 10, 100),
        _spec(2, "slowstrong", 0.98, 5, 10, 200)],
    "allbelow_eachother": [
        _spec(1, "a", 0.85, 1, 2, 300), _spec(2, "b", 0.8, 2, 4, 900),
        _spec(3, "c", 0.7, 0.5, 1, 100)],
    "lowbench_cheap": [
        _spec(1, "cheaplow", 0.5, 0.5, 1, 100), _spec(2, "mid", 0.7, 5, 10, 400),
        _spec(3, "top", 0.9, 20, 40, 800)],
    "efficiency_trap": [
        _spec(1, "cheapest", 0.62, 1, 2, 900),
        _spec(2, "pricey", 0.9, 1.5, 3, 900),
        _spec(3, "mid", 0.75, 1.2, 2.4, 900)],
    "load_saturated_best": [
        _spec(1, "bestbusy", 0.95, 1, 2, 100, load=0.0),
        _spec(2, "idleweak", 0.7, 2, 4, 300, load=1.0)],
    "reliability_split": [
        _spec(1, "reliable", 0.75, 5, 10, 500, succ=0.99),
        _spec(2, "flaky", 0.85, 1, 2, 100, succ=0.4)],
}


def _old_ranking_top(ranked):
    """Pre-fix ranking order reconstructed from the (unchanged) score field:
    weighted-score sort with model_id tiebreak (ranking.py pre-fix line)."""
    if not ranked:
        return None
    return sorted(ranked, key=lambda c: (-c.score, c.model_id))[0].name


# --------------------------------------------------------------------------- #
# Functional dispatch seeding (real ORM rows + real executions._route)
# --------------------------------------------------------------------------- #

_DISPATCH_SPECS = [
    # name, bench (extra scalar), input/1M, output/1M, latency_ms (extra)
    ("cheapweak", 0.55, 1.0, 2.0, 100),
    ("strongexp", 0.95, 20.0, 40.0, 800),
    ("mid", 0.75, 5.0, 10.0, 400),
]

_ROUTE_ANALYSIS = {
    "intent": "code", "task_category": "coding", "complexity": 3,
    "required_capabilities": ["coding"], "required_tools": [],
    "expected_deliverable": "x", "context_tokens_estimate": 2000,
    "execution_budget_usd": 10.0, "recommended_mode": "SINGLE",
}


def _seed_dispatch(db, org_policy_name=None, priced=True, specs=_DISPATCH_SPECS):
    from app.models import (
        Execution, Model, ModelCapability, ModelPricing,
        Organization, Provider, RoutingPolicy,
    )
    from app.services.analyzer import OptimizationProfile

    org = Organization(name="Org", slug="org1", is_active=True)
    db.add(org)
    db.flush()
    prov = Provider(name="p1", kind="openai-compatible",
                    is_enabled=True, is_healthy=True)
    db.add(prov)
    db.flush()
    models = {}
    for name, bench, ic, oc, lat in specs:
        m = Model(provider_id=prov.id, organization_id=org.id, name=name,
                  is_enabled=True, is_verified=True, context_window=128000,
                  supports_tools=True,
                  extra={"bench_score": bench, "latency_ms": lat})
        db.add(m)
        db.flush()
        db.add(ModelCapability(model_id=m.id, capability="coding"))
        if priced:
            db.add(ModelPricing(model_id=m.id, input_cost_per_1m=ic,
                                output_cost_per_1m=oc, currency="USD"))
        models[name] = m
    ex = Execution(organization_id=org.id,
                   prompt="do coding task please write code", budget=None)
    db.add(ex)
    db.flush()
    if org_policy_name:
        db.add(RoutingPolicy(
            organization_id=org.id, name=org_policy_name,
            profile=OptimizationProfile.BALANCED,
            is_default=True, is_active=True))
    db.commit()
    db.refresh(ex)
    return org, prov, models, ex


def _route_call(db, ex, profile="BALANCED", strategy=None, manual=None, budget=None):
    return executions_api._route(
        db, ex.id, dict(_ROUTE_ANALYSIS), [], profile, budget, "SINGLE",
        strategy=strategy, manual_model=manual)


# --------------------------------------------------------------------------- #
# Endpoint functional helper
# --------------------------------------------------------------------------- #

class _FakeUser:
    id = 1
    is_admin = True


def _endpoint_profiles():
    def prof(mid, name, bench, ic, oc, status="active"):
        return ModelProfile(
            model_id=mid, name=name, display_name=name, provider_id=1,
            provider_name="p", status=status, enabled=True, healthy=True,
            capabilities={"coding"}, modalities={"text"},
            context_window=128000, max_output=4096, supports_tools=True,
            supports_streaming=True, supports_structured=True,
            input_cost=ic, output_cost=oc,
            benchmark={"coding": bench}, extra={})

    return [
        prof(1, "cheapweak", 0.65, 1.0, 2.0),
        prof(2, "strongexp", 0.95, 20.0, 40.0),
        prof(3, "deprecatedbest", 0.99, 1.0, 2.0, status="deprecated"),
    ]


def _call_endpoint(monkeypatch, db, profiles, policy, model_id=None):
    import app.services.model_profile as mp

    monkeypatch.setattr(intelligence_api, "_orgs", lambda db_, user_: [])
    monkeypatch.setattr(intelligence_api, "_cross", lambda: True)
    monkeypatch.setattr(
        mp, "build_profiles", lambda db_, organization_id=None: list(profiles))
    return intelligence_api.get_intelligence_rankings(
        domain="coding", policy=policy, model_id=model_id,
        user=_FakeUser(), db=db)


# --------------------------------------------------------------------------- #
# RU-21: price units (claimed FIXED)
# --------------------------------------------------------------------------- #

def test_ru21_input_price_is_per_1m_everywhere():
    assert _price_per_1k(10.0, "input_price") == pytest.approx(0.01)
    assert _price_per_1k(20.0, "output_price") == pytest.approx(0.02)
    base = dict(model_id="m", id="m", enabled=True,
                provider={"enabled": True, "healthy": True},
                capabilities=["coding"], context_window=128000,
                bench_score=0.8, latency_ms=100)
    by_bare = _normalize_candidate({**base, "input_price": 10.0, "output_price": 20.0})
    by_million = _normalize_candidate(
        {**base, "input_cost_per_million": 10.0, "output_cost_per_million": 20.0})
    by_1m = _normalize_candidate(
        {**base, "input_cost_per_1m": 10.0, "output_cost_per_1m": 20.0})
    by_1k = _normalize_candidate(
        {**base, "input_cost_per_1k_tokens": 0.01, "output_cost_per_1k_tokens": 0.02})
    expected = 2000 / 1e6 * 10 + 768 / 1e6 * 20  # $0.03536, per-1M semantics
    for norm in (by_bare, by_million, by_1m, by_1k):
        assert _estimate_cost(norm, 2000, 768) == pytest.approx(expected)
    # The 1000x mislabel is gone (pre-fix by_bare estimated $35.36).
    assert _estimate_cost(by_bare, 2000, 768) < 1.0


def test_ru21_builder_emits_consistent_per_1m_and_per_1k_keys(db_session):
    _org, _prov, _models, _ex = _seed_dispatch(db_session)
    cands = {c["model_id"]: c
             for c in executions_api._routing_candidates(db_session)}
    cheap = cands["cheapweak"]
    assert cheap["input_price"] == pytest.approx(1.0)
    assert cheap["input_cost_per_1m"] == pytest.approx(1.0)
    assert cheap["input_cost_per_1k_tokens"] == pytest.approx(0.001)
    assert cheap["output_price"] == pytest.approx(2.0)
    assert cheap["output_cost_per_1m"] == pytest.approx(2.0)
    assert cheap["output_cost_per_1k_tokens"] == pytest.approx(0.002)
    # Router normalization of the builder shape prices mid at $0.01768/task
    # (2000in/768out at $5/$10 per 1M) — pre-fix this was $17.68.
    norm = _normalize_candidate(cands["mid"])
    assert _estimate_cost(norm, 2000, 768) == pytest.approx(0.01768)


def test_newdefect_mixed_none_per1k_key_reinflates_1000x():
    # ND-6 FIXED (2026-12-13): pricing keys are now selected by non-None
    # VALUE, so a present-but-None per-1k key no longer shadows a valid
    # per-1M/input_price value.  Estimate is the correct $0.03536.
    cand = dict(
        model_id="mix", id="mix", enabled=True,
        provider={"enabled": True, "healthy": True},
        capabilities=["coding"], context_window=128000, bench_score=0.8,
        input_cost_per_1k_tokens=None, input_price=10.0,
        output_cost_per_1k_tokens=None, output_price=20.0)
    norm = _normalize_candidate(cand)
    assert norm["pricing_known"] is True  # _first skips the Nones
    assert _estimate_cost(norm, 2000, 768) == pytest.approx(0.03536)


# --------------------------------------------------------------------------- #
# RU-16: unknown pricing (claimed FIXED under a budget)
# --------------------------------------------------------------------------- #

def test_ru16_pricing_known_matrix():
    base = dict(model_id="x", id="x", enabled=True,
                provider={"enabled": True, "healthy": True},
                capabilities=["coding"], context_window=128000,
                bench_score=0.8)
    cases = [
        ({}, False),
        ({"input_price": None, "output_price": None}, False),
        ({"input_price": 10.0}, False),                    # output unknown
        ({"output_price": 20.0}, False),                   # input unknown
        ({"input_price": 0.0, "output_price": 0.0}, True),  # legit free
        ({"input_price": 10.0, "output_price": 20.0}, True),
        ({"input_cost_per_1k_tokens": 0.01,
          "output_cost_per_1k_tokens": 0.02}, True),
        ({"cost_per_task": 0.01}, True),
        ({"cost": 0.01}, True),                            # generic legacy key
        ({"input_price": "10", "output_price": "20"}, True),
        ({"input_price": True, "output_price": 20.0}, False),
    ]
    for over, expected in cases:
        norm = _normalize_candidate({**base, **over})
        assert norm["pricing_known"] is expected, over


def test_ru16_unknown_pricing_rejected_only_when_budget_present():
    mystery = dict(
        model_id="mystery", id="mystery", enabled=True,
        provider={"enabled": True, "healthy": True},
        capabilities=["coding"], context_window=128000, supports_tools=True,
        bench_score=0.9, latency_ms=100,
        input_price=None, output_price=None)
    priced = dict(mystery, model_id="priced", id="priced",
                  input_cost_per_million=1.0, output_cost_per_million=2.0)
    priced.pop("input_price")
    priced.pop("output_price")

    # Budget present ($0.01; priced costs $0.003536): unknown-pricing
    # candidate is hard-rejected, not $0-wins.
    decision = ModelRouter.route(
        _analysis(), None, "BALANCED", 0.01, [mystery, priced],
        strategy="MAX_EFFICIENCY")
    assert decision.selected_model_id == "priced"
    reasons = " ".join(r["reason"] for r in decision.rejected)
    assert "unknown pricing with budget limit" in reasons

    # No budget: still eligible (not rejected), but canonical MAX_EFFICIENCY
    # ranks unknown cost as +inf rather than $0.00, so the priced peer wins —
    # unknown pricing no longer masquerades as free (canonical unification).
    decision_nb = ModelRouter.route(
        _analysis(), None, "BALANCED", None, [mystery, priced],
        strategy="MAX_EFFICIENCY")
    assert decision_nb.selected_model_id == "priced"
    _reasons_nb = " ".join(r["reason"] for r in decision_nb.rejected)
    assert "unknown pricing" not in _reasons_nb
    if "mystery" in decision_nb.score_breakdown:
        assert decision_nb.score_breakdown["mystery"]["pricing_known"] is False


def test_newdefect_unpriced_registry_with_any_budget_routes_to_mock_echo(db_session):
    # ND-5 FIXED (2026-12-13): with every candidate unpriced and a budget
    # set, _route now fails loudly (HTTP 402) instead of rejecting all
    # candidates into the generic mock-echo substitution.
    from fastapi import HTTPException

    from app.models import Execution as _Exec

    _seed_dispatch(db_session, priced=False)
    ex_row = db_session.query(_Exec).first()
    with pytest.raises(HTTPException) as ei:
        _route_call(db_session, ex_row, budget=0.01)
    assert ei.value.status_code == 402
    db_session.rollback()

    # Same registry without a budget: the real model is selected at $0.00.
    ex_row2 = db_session.query(_Exec).first()
    decision2, _rat2 = _route_call(db_session, ex_row2, budget=None)
    assert decision2["selected_model_id"] in {"cheapweak", "mid", "strongexp"}
    assert float(decision2["estimated_cost"]) == pytest.approx(0.0)


# --------------------------------------------------------------------------- #
# RU-19: fabricated evidence in the dispatch builder (claimed FIXED)
# --------------------------------------------------------------------------- #

def test_ru19_builder_no_fabrication_and_zero_preserved(db_session):
    from app.models import Model, ModelCapability

    _org, prov, _models, _ex = _seed_dispatch(db_session)
    nobench = Model(provider_id=prov.id, name="nobench", is_enabled=True,
                    is_verified=True, context_window=128000, extra={})
    db_session.add(nobench)
    db_session.flush()
    db_session.add(ModelCapability(model_id=nobench.id, capability="coding"))
    zero = Model(provider_id=prov.id, name="zerobench", is_enabled=True,
                 is_verified=True, context_window=128000,
                 extra={"bench_score": 0.0, "latency_ms": 0.0,
                        "benchmark": {"coding": 0.99}})
    db_session.add(zero)
    db_session.flush()
    db_session.add(ModelCapability(model_id=zero.id, capability="coding"))
    db_session.commit()

    cands = {c["model_id"]: c
             for c in executions_api._routing_candidates(db_session)}
    # Absent evidence stays absent (no 0.7 / 500 fabrication).
    assert "bench_score" not in cands["nobench"]
    assert "latency_ms" not in cands["nobench"]
    # Genuine 0.0 is preserved (the old `or 0.7` overwrote it).
    assert cands["zerobench"]["bench_score"] == pytest.approx(0.0)
    assert cands["zerobench"]["latency_ms"] == pytest.approx(0.0)
    # PARTIAL residue: the domain benchmark dict is still NOT carried —
    # only the scalar extra bench_score/latency_ms are read.
    assert "benchmarks" not in cands["zerobench"] and "benchmark" not in cands["zerobench"]


def test_ru19_router_still_assumes_070_when_absent_but_flags_it():
    cand = dict(model_id="nobench", id="nobench", enabled=True,
                provider={"enabled": True, "healthy": True},
                capabilities=["coding"], context_window=128000,
                supports_tools=True, latency_ms=100,
                input_cost_per_million=1.0, output_cost_per_million=2.0)
    decision = ModelRouter.route(
        _analysis(), None, "BALANCED", None, [cand], strategy="BALANCED")
    bd = decision.score_breakdown["nobench"]
    # Builder omission -> router's own 0.70 neutral assumption (passes the
    # 0.60 BALANCED threshold), but honestly flagged as an assumption.
    assert bd["bench"] == pytest.approx(0.7)
    assert bd["is_assumption"] is True
    assert "unmeasured benchmark penalized" in bd["history_status"]


# --------------------------------------------------------------------------- #
# RU-18: strategy resolution in dispatch (claimed FIXED)
# --------------------------------------------------------------------------- #

def test_ru18_dispatch_org_policy_changes_pick(db_session):
    # ND-4 FIXED (2026-12-13): with no user strategy and no org policy,
    # dispatch preserves the legacy profile path (ECONOMY → cheapest
    # eligible cheapweak) instead of silently flipping to AUTOMATIC.
    _seed_dispatch(db_session, org_policy_name=None)
    ex = db_session.query(__import__("app.models", fromlist=["Execution"]).Execution).first()
    dec, _ = _route_call(db_session, ex, profile="ECONOMY")
    assert dec["selected_model_id"] == "cheapweak"

    # Org MAX_QUALITY policy now actually reaches dispatch.
    db_session.rollback()
    for t in ("routing_policies", "executions", "model_pricing",
              "model_capabilities", "models", "providers", "organizations"):
        from sqlalchemy import text as _t
        db_session.execute(_t(f"DELETE FROM {t}"))
    db_session.commit()
    _seed_dispatch(db_session, org_policy_name="MAX_QUALITY")
    ex2 = db_session.query(
        __import__("app.models", fromlist=["Execution"]).Execution).first()
    dec2, _ = _route_call(db_session, ex2, profile="BALANCED")
    assert dec2["selected_model_id"] == "strongexp"
    assert dec2["strategy"] == "MAX_QUALITY"


def test_ru18_org_automatic_row_does_not_break_anything(db_session):
    _seed_dispatch(db_session, org_policy_name="AUTOMATIC")
    ex = db_session.query(
        __import__("app.models", fromlist=["Execution"]).Execution).first()
    dec, rationale = _route_call(db_session, ex, profile="ECONOMY")
    # No exception; org AUTOMATIC row engages the pipeline.  Canonical
    # AUTOMATIC scoring picks cheapweak (post-unification semantics).
    assert dec["selected_model_id"] == "cheapweak"
    assert dec["strategy"] == "AUTOMATIC"


def test_newdefect_route_resolve_strategy_kwarg_is_dead(db_session):
    # ND-3 FIXED (2026-12-13): _route now calls
    # resolve_strategy(user_preference=...) correctly.
    src = inspect.getsource(executions_api._route)
    assert "user_preference=strategy" in src
    assert "preference=strategy" not in src.replace("user_preference=strategy", "")
    assert "organization_id" in src and "db_session" in src
    # The router-level resolution (the mechanism that actually works):
    _seed_dispatch(db_session, org_policy_name="MAX_QUALITY")
    org = db_session.query(
        __import__("app.models", fromlist=["Organization"]).Organization).first()
    cands = [_normalize_candidate(c) for c in executions_api._routing_candidates(db_session)]
    # route() normalizes raw dicts itself; pass raw dicts:
    raw = executions_api._routing_candidates(db_session)
    dec = ModelRouter().route(
        _ROUTE_ANALYSIS, [], "BALANCED", None, raw,
        db_session=db_session, organization_id=org.id)
    assert dec.strategy == RoutingStrategy.MAX_QUALITY
    assert dec.strategy_source == "organization"
    assert dec.selected_model_id == "strongexp"


def test_newdefect_org_policy_lookup_without_org_id_matches_any_org(db_session):
    # ND-9 FIXED (2026-12-13): without an organization_id, policy lookup
    # returns no row — another tenant's MAX_QUALITY policy must NOT apply.
    _seed_dispatch(db_session, org_policy_name="MAX_QUALITY")
    raw = executions_api._routing_candidates(db_session)
    dec = ModelRouter().route(
        _ROUTE_ANALYSIS, [], "BALANCED", None, raw, db_session=db_session)
    assert dec.strategy == RoutingStrategy.AUTOMATIC
    assert dec.strategy_source == "default"


def test_ru18_manual_forced_in_route(db_session):
    _seed_dispatch(db_session)
    ex = db_session.query(
        __import__("app.models", fromlist=["Execution"]).Execution).first()
    # manual_model forces MANUAL even over an explicit user strategy.
    dec, _ = _route_call(db_session, ex, profile="BALANCED",
                         strategy="MAX_QUALITY", manual="cheapweak")
    assert dec["selected_model_id"] == "cheapweak"
    assert dec["strategy"] == "MANUAL"
    assert dec["candidates"][0]["history_status"] == "manual passthrough"
    # Unknown manual model: explicit 400, never a silent substitution.
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        _route_call(db_session, ex, manual="nope")
    assert ei.value.status_code == 400


def test_ru18_db_session_sqlite_transaction_intact_and_history_status(db_session):
    # Passing the live session into route() does NOT break the in-memory
    # sqlite transaction (candidates are still a plain list; session read-only).
    # Canonical unification: observations resolve through HistoryStore on the
    # session path for every dispatch, so history_status carries the
    # insufficient-history reason (measured post-canonical).
    from app.models import Execution, RoutingDecision

    _seed_dispatch(db_session)
    ex = db_session.query(Execution).first()
    dec, _ = _route_call(db_session, ex, profile="BALANCED")
    assert dec["selected_model_id"] == "mid"
    assert db_session.query(RoutingDecision).count() == 1  # visible in txn
    for c in dec["candidates"]:
        assert c["history_status"] == "insufficient history (0 samples < 5 required)"
    db_session.rollback()
    assert db_session.query(RoutingDecision).count() == 0  # still queryable
    dec2, _ = _route_call(db_session, ex, profile="BALANCED")
    assert dec2["selected_model_id"] == "mid"  # second call in same session works
    db_session.commit()


def test_ru18_endpoint_src_descriptors_and_org_shadow(db_session):
    # Endpoint half of RU-18 is NOT fixed: no resolve_strategy call, and the
    # query default BALANCED is forwarded as a *user* preference, shadowing
    # org policy (router-level proof below with a real org row).
    src = inspect.getsource(intelligence_api.get_intelligence_rankings)
    assert "resolve_strategy" not in src
    _seed_dispatch(db_session, org_policy_name="MAX_QUALITY")
    org = db_session.query(
        __import__("app.models", fromlist=["Organization"]).Organization).first()
    raw = executions_api._routing_candidates(db_session)
    shadowed = ModelRouter().route(
        _ROUTE_ANALYSIS, [], "BALANCED", None, raw,
        strategy="BALANCED", db_session=db_session, organization_id=org.id)
    assert shadowed.strategy == RoutingStrategy.BALANCED
    assert shadowed.strategy_source == "user"  # org MAX_QUALITY never consulted


# --------------------------------------------------------------------------- #
# Endpoint labelling (claimed: router pick labelled; MANUAL no fake pick)
# --------------------------------------------------------------------------- #

def test_newdefect_endpoint_dry_run_always_validationerror(monkeypatch, db_session):
    # ND-1 FIXED (2026-12-13): the dry-run analysis dict now includes the
    # required execution_budget_usd, so the router produces a pick and the
    # labelling actually fires in production.
    profiles = _endpoint_profiles()
    for policy, model_id in [("BALANCED", None), ("MAX_QUALITY", None),
                             ("MAX_EFFICIENCY", None), ("FASTEST", None),
                             ("NONSENSE", None), ("MANUAL", 1)]:
        out = _call_endpoint(monkeypatch, db_session, profiles, policy, model_id)
        assert out, policy
        assert all(r["router_pick_model_id"] is not None for r in out), policy
        assert sum(1 for r in out if r["is_router_pick"]) == 1, policy
        assert all(not (r["router_note"] or "") for r in out), policy
    # ...while the ranking pick is still flagged on row 0.
    out = _call_endpoint(monkeypatch, db_session, profiles, "BALANCED")
    assert out[0]["is_ranking_pick"] is True
    assert out[0]["name"] == "cheapweak"  # canonical eligibility demotes deprecated


def test_newdefect_manual_without_model_id_still_flags_ranking_pick(monkeypatch, db_session):
    # ND-8 FIXED (2026-12-13): MANUAL without model_id flags NO ranking pick.
    out = _call_endpoint(monkeypatch, db_session, _endpoint_profiles(), "MANUAL")
    assert all(r["router_pick_model_id"] is None for r in out)
    assert "MANUAL requires" in out[0]["router_note"]
    assert all(r["is_ranking_pick"] is False for r in out)
    assert out[0]["name"] == "cheapweak"  # canonical eligibility demotes deprecated


def test_newdefect_endpoint_style_candidates_would_pick_deprecated_if_analysis_fixed(db_session):
    # What the dry-run *would* pick if the analysis dict were valid: the
    # builder drops lifecycle status and latency, so BALANCED picks the
    # deprecated model and FASTEST degenerates to a cost tiebreak over
    # assumed-equal 1000ms latencies.  Even a fixed dry-run would not
    # match production dispatch wiring (which carries extra latency_ms).
    profiles = _endpoint_profiles()
    cands = []
    for p in profiles:
        cand = {
            "model_id": str(p.model_id), "id": p.model_id,
            "enabled": True, "provider": {"id": 1, "healthy": True},
            "capabilities": ["coding"], "context_window": 128000,
            "supports_tools": True, "bench_score": p.benchmark["coding"],
            "input_cost_per_1m": p.input_cost,
            "output_cost_per_1m": p.output_cost, "system_load": None,
        }
        cands.append(cand)
    ana = dict(_ROUTE_ANALYSIS, task_category="general",
               required_capabilities=[], context_tokens_estimate=10,
               complexity=2)
    dec = ModelRouter().route(ana, [], "BALANCED", None, cands,
                              strategy="BALANCED", db_session=db_session)
    assert dec.selected_model_id == "3"  # deprecatedbest
    decf = ModelRouter().route(ana, [], "BALANCED", None, cands,
                               strategy="FASTEST", db_session=db_session)
    # Canonical FASTEST no-evidence guard: latency unmeasured everywhere ->
    # score order (deprecatedbest has top bench+cheap profile here).
    assert decf.selected_model_id == "3"


def test_newdefect_frontend_does_not_consume_router_labels():
    # ND-2 FIXED (2026-12-13): the TS type carries the label fields and the
    # admin table renders ROUTER PICK / SIMULATION #1 markers + the note.
    root = Path(__file__).resolve().parents[2] / "frontend"
    lib = (root / "lib" / "intelligence.ts").read_text(encoding="utf-8")
    comp = (root / "components" / "admin" / "ModelIntelligence.tsx").read_text(encoding="utf-8")
    assert "is_router_pick" in lib and "router_pick_model_id" in lib
    assert "is_router_pick" in comp and "router_note" in comp
    assert "is_ranking_pick" in comp


# --------------------------------------------------------------------------- #
# RU-03 / RU-05 / RU-07: lexicographic policy semantics
# --------------------------------------------------------------------------- #

def test_ru03_max_quality_ranking_is_bench_lexicographic_not_quality_combined():
    # ND-7 FIXED (2026-12-13): ranking MAX_QUALITY now sorts by the same
    # bench+observed quality_combined blend as the router (0.571/0.429), so
    # reliability_split agrees: reliable (.75 bench/.99 succ) beats flaky
    # (.85 bench/.40 succ) on BOTH systems.
    specs = HAND_SCENARIOS["reliability_split"]
    assert _rank_top(specs, "MAX_QUALITY") == "reliable"
    assert _route_top(specs, "MAX_QUALITY") == "reliable"
    # Bench-tied pair: ranking's second key (reliability) does agree.
    tied = [_spec(1, "reliable", 0.8, 5, 10, 500, succ=0.99),
            _spec(2, "flaky", 0.8, 1, 2, 100, succ=0.4)]
    assert _rank_top(tied, "MAX_QUALITY") == _route_top(tied, "MAX_QUALITY") == "reliable"


def test_ru05_fastest_ranking_and_ru07_router_fastest_fixed_with_history():
    specs = HAND_SCENARIOS["fast_vs_quality"]
    assert _rank_top(specs, "FASTEST") == _route_top(specs, "FASTEST") == "fastweak"
    # RU-07: candidate latencies tied, observed avgs differ -> observed wins.
    specs2 = [_spec(1, "aaa", 0.8, 5, 10, 500), _spec(2, "bbb", 0.8, 5, 10, 500)]
    dec = ModelRouter.route(
        _analysis(), None, "BALANCED", None, _candidates(specs2),
        strategy="FASTEST",
        observed_stats=_observed(specs2, {
            "aaa": {"avg_latency_ms": 5000}, "bbb": {"avg_latency_ms": 50}}))
    assert dec.score_breakdown["bbb"]["latency_ms_used"] < \
        dec.score_breakdown["aaa"]["latency_ms_used"]
    assert dec.selected_model_id == "bbb"


def test_landscape_hand_scenario_counts():
    func = prod = legacy = 0
    per_policy_func = {p: 0 for p in POLICIES}
    for specs in HAND_SCENARIOS.values():
        for policy in POLICIES:
            f = _rank_top(specs, policy) == _route_top(specs, policy)
            func += f
            per_policy_func[policy] += f
            prod += (_rank_top(specs, policy, history=None)
                     == _route_top(specs, policy, observed=None))
            legacy += (_rank_top(specs, policy, history=None)
                       == _route_legacy_top(specs, policy))
    # Audit §3.2 (pre-fix): 22/21/24 func/prod/legacy; per-policy func 6/5/6/5.
    # Canonical unification (2026-12-13): func EXACT 32/32 (8/8 per policy);
    # prod/legacy rows use asymmetric evidence wiring by construction.
    assert (func, prod, legacy) == (32, 28, 27)
    assert per_policy_func == {
        "BALANCED": 8, "MAX_QUALITY": 8, "MAX_EFFICIENCY": 8, "FASTEST": 8}


def test_landscape_random_grid_counts_and_maxquality_regression():
    rng = random.Random(20261213)
    all_specs = []
    for _trial in range(60):
        all_specs.append([
            _spec(i + 1, f"m{i + 1}", round(rng.uniform(0.45, 0.98), 3),
                  round(rng.uniform(0.5, 20), 2), round(rng.uniform(1, 60), 2),
                  rng.choice([100, 250, 500, 1000, 2500, 5000]),
                  succ=round(rng.uniform(0.5, 0.99), 3))
            for i in range(4)
        ])
    agree = {p: dict(func=0, prod=0, legacy=0, oldrank=0) for p in POLICIES}
    for specs in all_specs:
        for policy in POLICIES:
            ranked_same = _ranked(specs, policy, history="same")
            new_top = ranked_same[0].name if ranked_same else None
            rt = _route_top(specs, policy)
            agree[policy]["func"] += (new_top == rt)
            if policy in ("MAX_QUALITY", "FASTEST"):
                agree[policy]["oldrank"] += (_old_ranking_top(ranked_same) == rt)
            ranked_none_top = _rank_top(specs, policy, history=None)
            agree[policy]["prod"] += (
                ranked_none_top == _route_top(specs, policy, observed=None))
            agree[policy]["legacy"] += (
                ranked_none_top == _route_legacy_top(specs, policy))

    total_func = sum(v["func"] for v in agree.values())
    total_prod = sum(v["prod"] for v in agree.values())
    total_legacy = sum(v["legacy"] for v in agree.values())
    # Audit §3.1 (pre-fix): func 165, prod 176, legacy 153 of 240.
    # Canonical unification (2026-12-13): identical-evidence agreement EXACT
    # 240/240 every policy.  prod/legacy rows simulate asymmetric evidence.
    assert (total_func, total_prod, total_legacy) == (240, 169, 150)
    assert {p: v["func"] for p, v in agree.items()} == {
        "BALANCED": 60, "MAX_QUALITY": 60, "MAX_EFFICIENCY": 60, "FASTEST": 60,
    }
    # Old weighted ranking reconstructed from the (unchanged) score field:
    assert agree["MAX_QUALITY"]["oldrank"] == 47
    assert agree["FASTEST"]["oldrank"] == 50
    # Prod-wiring FASTEST (no latency evidence): score-order guard applies on
    # the ranking side; agreement 34/60 (audit level, different context).
    assert agree["FASTEST"]["prod"] == 34
    assert agree["FASTEST"]["legacy"] == 26
    assert {p: v["prod"] for p, v in agree.items()} == {
        "BALANCED": 47, "MAX_QUALITY": 38, "MAX_EFFICIENCY": 50, "FASTEST": 34}


# --------------------------------------------------------------------------- #
# Still-open RUs: measured current divergence (characterization)
# --------------------------------------------------------------------------- #

def test_still_open_policy_divergences_ru01_ru02_ru04_ru06_ru09_ru24():
    # Canonical unification (2026-12-13): equivalent evidence now agrees on
    # both entry points for these scenarios (measured).
    specs = HAND_SCENARIOS["allbelow_eachother"]
    assert _rank_top(specs, "BALANCED") == "c"
    assert _route_top(specs, "BALANCED") == "c"
    # RU-02 resolved: canonical BALANCED floor 0.60 applies in rank() too.
    specs = HAND_SCENARIOS["lowbench_cheap"]
    assert _rank_top(specs, "BALANCED") == "mid"
    assert _route_top(specs, "BALANCED") == "mid"
    # RU-04 resolved: canonical MAX_EFFICIENCY floor+cheapest both sides.
    assert _rank_top(specs, "MAX_EFFICIENCY") == "mid"
    assert _route_top(specs, "MAX_EFFICIENCY") == "mid"
    # RU-06 latency source: ranking p95 vs router observed avg.
    specs6 = [_spec(1, "p95fast_avgslow", 0.8, 5, 10, 1000),
              _spec(2, "p95slow_avgfast", 0.8, 5, 10, 100)]
    hist6 = _history(specs6, {
        1: {"p95_latency_ms": 100, "avg_latency_ms": 1000},
        2: {"p95_latency_ms": 1000, "avg_latency_ms": 100}})
    ranked6 = rank(_profiles(specs6), task_domain="coding", policy="FASTEST",
                   history=hist6)
    dec6 = ModelRouter.route(
        _analysis(), None, "BALANCED", None, _candidates(specs6),
        strategy="FASTEST",
        observed_stats=_observed(specs6, {
            "p95fast_avgslow": {"avg_latency_ms": 1000},
            "p95slow_avgfast": {"avg_latency_ms": 100}}))
    # RU-06 resolved: canonical latency preference is avg-first on both
    # adapters, so both pick the avg-fast model.
    assert ranked6[0].name == "p95slow_avgfast"
    assert dec6.selected_model_id == "p95slow_avgfast"
    # RU-09 resolved: saturated model ineligible on both canonical paths.
    specs9 = HAND_SCENARIOS["load_saturated_best"]
    assert _rank_top(specs9, "MAX_EFFICIENCY") == "idleweak"
    assert _route_top(specs9, "MAX_EFFICIENCY") == "idleweak"
    # RU-24 resolved: no-history/no-observed wiring now agrees canonically.
    specs24 = HAND_SCENARIOS["tradeoff3"]
    assert _rank_top(specs24, "BALANCED", history=None) == "m2"
    assert _route_top(specs24, "BALANCED", observed=None) == "m2"


def _elig_pair(profile_over=None, cand_over=None, drop_cand_keys=(),
               elig_kw=None, router_ctx=None):
    profile = _profiles([_spec(1, "m1", 0.9, 1, 2, 500)])[0]
    cand = _candidates([_spec(1, "m1", 0.9, 1, 2, 500)])[0]
    for key, value in (profile_over or {}).items():
        setattr(profile, key, value)
    cand.update(cand_over or {})
    for key in drop_cand_keys:
        cand.pop(key, None)
    elig_kw = elig_kw or {}
    eligible, rejected = filter_eligible([profile], **elig_kw)
    ctx = dict(required_caps={_canonical_capability("coding")},
               needs_tools=False, user_tier=None, mode=ExecutionMode.SINGLE,
               needed_tokens=2000, output_tokens=768, budget_limit=None)
    ctx.update(router_ctx or {})
    reasons = _hard_filter_reasons(_normalize_candidate(cand), ctx)
    return bool(eligible), bool(rejected), reasons


def test_still_open_eligibility_divergences_ru10_ru11_ru12_ru13_ru14_ru15_ru17_ru26():
    # RU-10 resolved (canonical): both reject deprecated/discovered.
    for status in ("deprecated", "discovered"):
        keep_e, _r, reasons = _elig_pair(
            profile_over={"status": status}, cand_over={"status": status})
        assert keep_e is False and reasons != [], status
    # RU-11: profile-side model-unhealthy rejects.  Candidate side has no
    # model-level healthy field in this fixture (provider health is its
    # analogue), so router reasons stay empty here — fixture-context diff,
    # canonical eligibility itself is shared.
    keep_e, _r, reasons = _elig_pair(profile_over={"healthy": False})
    assert keep_e is False and reasons == []
    # RU-12 resolved: undeclared capabilities reject on both paths.
    keep_e, _r, reasons = _elig_pair(
        profile_over={"capabilities": set()}, drop_cand_keys=("capabilities",),
        elig_kw=dict(required_capabilities=("coding",)))
    assert keep_e is False and reasons != []
    # RU-13 resolved: capability aliases canonicalize on BOTH adapters
    # ("code" satisfies "coding").
    keep_e, _r, reasons = _elig_pair(
        profile_over={"capabilities": {"code"}},
        cand_over={"capabilities": ["code"]},
        elig_kw=dict(required_capabilities=("coding",)))
    assert keep_e is True and reasons == []
    # RU-14 resolved: unknown context rejects on both paths.
    keep_e, _r, reasons = _elig_pair(
        profile_over={"context_window": None},
        cand_over={"context_window": 0},
        elig_kw=dict(min_context=8000),
        router_ctx={"needed_tokens": 8000})
    assert keep_e is False and reasons != []
    # RU-15 token basis REMAINS a legitimate context diff: eligibility uses
    # assumed 2000/800 tokens (no actual estimate at that API), router uses
    # the real 100k-token need.  Pinned as-is.
    keep_e, _r, reasons = _elig_pair(
        profile_over={"input_cost": 10.0, "output_cost": 20.0},
        cand_over={"input_cost_per_million": 10.0,
                   "output_cost_per_million": 20.0},
        elig_kw=dict(budget=0.05),
        router_ctx={"budget_limit": 0.05, "needed_tokens": 100000})
    assert keep_e is True and reasons != []
    # RU-17 resolved: saturated rejects on both canonical paths.
    snap = _load_snap(0.0)
    keep_e, _r, reasons = _elig_pair(
        profile_over={"extra": {"system_load": snap}},
        cand_over={"system_load": snap})
    assert keep_e is False and reasons != []
    # RU-26 disjoint feature sets (streaming eligibility-only).
    keep_e, _r, reasons = _elig_pair(
        profile_over={"supports_streaming": False},
        elig_kw=dict(need_streaming=True))
    assert keep_e is False and reasons == []


def test_still_open_ru20_receipt_unlabelled_and_breakdown_not_persisted():
    mystery = dict(model_id="mystery", id="mystery", enabled=True,
                   provider={"enabled": True, "healthy": True},
                   capabilities=["coding"], context_window=128000,
                   supports_tools=True, bench_score=0.7, latency_ms=500.0,
                   input_price=None, output_price=None, system_load=None)
    decision = ModelRouter.route(
        _analysis(), None, "BALANCED", None, [mystery],
        strategy="MAX_EFFICIENCY")
    assert decision.score_breakdown["mystery"]["is_assumption"] is True
    cand0 = decision.receipt["candidates"][0]
    assert cand0["components"]["bench_score"] == pytest.approx(0.7)
    # RU-20 FIXED: receipt components carry is_assumption labelling.
    assert "is_assumption" in str(cand0)
    # _route now emits score_breakdown in the ROUTE_DECISION event and
    # persists selected_model_id (integration fix); receipt labelling above.
    src = inspect.getsource(executions_api._route)
    assert "score_breakdown" in src


def test_still_open_ru22_env_namespaces_and_ru23_no_evidence_inflation(monkeypatch):
    # RU-22: ROUTER_W_BENCH tunes only the router; ROUTER_W_QUALITY only ranking.
    monkeypatch.setenv("ROUTER_W_BENCH", "0.9")
    assert routing_weights()["bench"] == pytest.approx(0.9)
    assert default_weights()["quality"] == pytest.approx(0.35)
    monkeypatch.setenv("ROUTER_W_QUALITY", "0.9")
    assert default_weights()["quality"] == pytest.approx(0.9)
    assert routing_weights()["bench"] == pytest.approx(0.9)  # still from BENCH
    # RU-23: no-evidence model still scores 0.88 BALANCED and survives the
    # MAX_EFFICIENCY floor via the kept-best fallback.
    profile = ModelProfile(
        model_id=1, name="mystery", display_name="mystery", provider_id=1,
        provider_name="p", status="active", enabled=True, healthy=True,
        capabilities={"coding"}, context_window=128000, supports_tools=True,
        input_cost=None, output_cost=None, benchmark={}, extra={})
    balanced = rank([profile], task_domain="coding", policy="BALANCED")
    assert balanced[0].score == pytest.approx(0.88)
    eff = rank([profile], task_domain="coding", policy="MAX_EFFICIENCY")
    assert [c.name for c in eff] == ["mystery"]


def test_still_open_ru27_endpoint_ranks_deprecated_first(monkeypatch, db_session):
    # RU-27 resolved by canonical eligibility inside rank(): deprecated is
    # demoted below eligible models (returned last, flagged ineligible).
    out = _call_endpoint(monkeypatch, db_session, _endpoint_profiles(), "BALANCED")
    assert out[0]["name"] == "cheapweak"
    assert [r["name"] for r in out] == ["cheapweak", "strongexp", "deprecatedbest"]
    assert inspect.getsource(intelligence_api.get_intelligence_rankings).count(
        "filter_eligible") == 0
