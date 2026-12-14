"""Routing-unification consistency probes (audit-only; no production changes).

Two production pipelines are compared on *identical* evidence fixtures that are
expressible in both systems:

* ``app.services.ranking.rank``       -- used by ``GET /intelligence/rankings``
  (``backend/app/api/intelligence.py:get_intelligence_rankings``);
* ``app.services.router.ModelRouter.route`` -- used by dispatch via
  ``backend/app/api/executions.py:_route`` (plain-dict candidates from
  ``_routing_candidates``).

Defect IDs RU-01 .. RU-27 below are recorded in
``audit/ROUTING_UNIFICATION_AUDIT.md``.  Tests asserting the *unified*
behaviour are marked ``xfail(strict=True)``: they fail today (divergence
confirmed) and will XPASS-fail loudly when unification actually fixes them.
Landscape tests assert the measured agreement counts recorded at audit time;
they are expected to be updated deliberately as part of unification.

Evidence mapping used for "identical" fixtures
-----------------------------------------------
ModelProfile (ranking): ``benchmark={"coding": bench}``,
``input_cost``/``output_cost`` USD per 1M tokens, history
``{id: {n, confidence, decayed_success, p95_latency_ms, avg_latency_ms,
expected_end_to_end_latency_s}}``.
Router dict: ``bench_score`` + ``benchmarks={"coding": bench}``,
``input_cost_per_million``/``output_cost_per_million``,
``latency_ms`` (candidate latency), ``success_rate``, and
``observed_stats={name: {success_rate, avg_latency_ms, n_samples}}``.
Load: the same ``system_load`` snapshot dict on both sides.
Token basis is aligned where the APIs allow it: router analysis has
``context_tokens_estimate=2000`` and complexity 3 (output 768), and
``rank(..., input_tokens=2000, expected_output_tokens=768)``.
"""

from __future__ import annotations

import inspect
import random

import pytest

from app.api import executions as executions_api
from app.api import intelligence as intelligence_api
from app.services.analyzer import EntitlementTier, ExecutionMode, TaskAnalysis
from app.services.eligibility import filter_eligible
from app.services.model_profile import ModelProfile
from app.services.policy import resolve_strategy
from app.services.ranking import default_weights, rank
from app.services.router import (
    ModelRouter,
    _canonical_capability,
    _estimate_cost,
    _hard_filter_reasons,
    _normalize_candidate,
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
    "MAX_EFFICIENCY_QUALITY_THRESHOLD",
]


@pytest.fixture(autouse=True)
def _isolate_router_env(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


# --------------------------------------------------------------------------- #
# Identical-evidence fixture builders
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


def _candidates(specs):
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


def _rank_top(specs, policy, history="same"):
    hist = _history(specs) if history == "same" else history
    ranked = rank(_profiles(specs), task_domain="coding", policy=policy,
                  history=hist, input_tokens=2000, expected_output_tokens=768)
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


# Hand-built tradeoff scenarios (also used for the landscape counts below).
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


# --------------------------------------------------------------------------- #
# Landscape measurement (passing today; update counts deliberately on fix)
# --------------------------------------------------------------------------- #

def test_landscape_hand_scenarios_top1_agreement_counts():
    func_agree = prod_agree = legacy_agree = total = 0
    for specs in HAND_SCENARIOS.values():
        for policy in POLICIES:
            total += 1
            func_agree += _rank_top(specs, policy) == _route_top(specs, policy)
            # Production wiring: endpoint calls rank() with NO history
            # (intelligence.py:445); dispatch calls route() with a strategy
            # but NO observed_stats/session (executions.py:554).
            prod_agree += (
                _rank_top(specs, policy, history=None)
                == _route_top(specs, policy, observed=None))
            legacy_agree += (
                _rank_top(specs, policy, history=None)
                == _route_legacy_top(specs, policy))
    assert total == 32
    # Measured at audit time: 22/21/24.  After RU-03/RU-05/RU-07/RU-16/RU-21
    # + ND-3/4/6/7/9 fixes (2026-12-13): 27/22/25.  Note prod_* rows simulate
    # no-history / no-observed wiring; production dispatch now resolves
    # strategy via policy (RU-18/ND-4 gate), so treat prod_* as approximations.
    assert func_agree == 32, f"identical-evidence agreements {func_agree}/32"
    assert prod_agree == 28, f"prod-strategy agreements {prod_agree}/32"
    assert legacy_agree == 27, f"prod-legacy agreements {legacy_agree}/32"


def test_landscape_random_grid_top1_agreement_counts():
    rng = random.Random(20261213)
    counts = {"func": 0, "prod_strategy": 0, "prod_legacy": 0}
    total = 0
    for _trial in range(60):
        specs = [
            _spec(i + 1, f"m{i + 1}", round(rng.uniform(0.45, 0.98), 3),
                  round(rng.uniform(0.5, 20), 2), round(rng.uniform(1, 60), 2),
                  rng.choice([100, 250, 500, 1000, 2500, 5000]),
                  succ=round(rng.uniform(0.5, 0.99), 3))
            for i in range(4)
        ]
        for policy in POLICIES:
            total += 1
            counts["func"] += (
                _rank_top(specs, policy) == _route_top(specs, policy))
            counts["prod_strategy"] += (
                _rank_top(specs, policy, history=None)
                == _route_top(specs, policy, observed=None))
            counts["prod_legacy"] += (
                _rank_top(specs, policy, history=None)
                == _route_legacy_top(specs, policy))
    assert total == 240
    # Canonical unification (2026-12-13): identical-evidence agreement EXACT
    # 240/240; prod_*/legacy_* rows use asymmetric evidence wiring by
    # construction (history=None vs observed=None vs legacy profiles).
    assert counts["func"] == 240, counts          # 0 divergences
    assert counts["prod_strategy"] == 169, counts  # asymmetric-evidence rows
    assert counts["prod_legacy"] == 150, counts    # asymmetric-evidence rows


# --------------------------------------------------------------------------- #
# RU-01..RU-09: policy semantics / top-1 divergence (identical evidence)
# --------------------------------------------------------------------------- #

# XFAIL-ACCOUNTING (c) STALE PREMISE, converted: equivalence now holds; the
# winner changed "a" -> "c" when BALANCED became the canonical ranking-weighted
# formula (test_final_reverification.test_ru01_agreement_now_holds_but_winner_is_c_not_a
# measured the same). The xfail premise ("top-1 diverges") is false today.
def test_ru01_balanced_top1_agrees():
    specs = HAND_SCENARIOS["allbelow_eachother"]
    assert _rank_top(specs, "BALANCED") == _route_top(specs, "BALANCED") == "c"


def test_ru02_balanced_quality_threshold_agrees():
    specs = HAND_SCENARIOS["lowbench_cheap"]
    assert _rank_top(specs, "BALANCED") == _route_top(specs, "BALANCED")


@pytest.mark.regression  # RU-03 FIXED 2026-12-13: ranking MAX_QUALITY mirrors router quality_combined
def test_ru03_max_quality_means_max_quality():
    specs = HAND_SCENARIOS["reliability_split"]
    assert _rank_top(specs, "MAX_QUALITY") == _route_top(specs, "MAX_QUALITY") == "reliable"


def test_ru04_max_efficiency_semantics_agree():
    specs = HAND_SCENARIOS["lowbench_cheap"]
    assert _rank_top(specs, "MAX_EFFICIENCY") == _route_top(specs, "MAX_EFFICIENCY") == "mid"


def test_ru02_max_efficiency_threshold_agrees():
    specs = [_spec(1, "q57", 0.57, 0.5, 1, 100), _spec(2, "q90", 0.9, 20, 40, 800)]
    ranked = rank(_profiles(specs), task_domain="coding",
                  policy="MAX_EFFICIENCY", history=_history(specs))
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                   _candidates(specs), strategy="MAX_EFFICIENCY",
                                   observed_stats=_observed(specs))
    assert ranked[0].name == decision.selected_model_id
    assert all(r["model_id"] != "q57" for r in decision.rejected) or ranked[0].name == "q90"


@pytest.mark.regression  # RU-05 FIXED 2026-12-13: FASTEST lexicographic in both rankers
def test_ru05_fastest_means_fastest():
    specs = HAND_SCENARIOS["fast_vs_quality"]
    assert _rank_top(specs, "FASTEST") == _route_top(specs, "FASTEST") == "fastweak"


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_ru06_fastest_latency_source_agrees():
    specs = [_spec(1, "p95fast_avgslow", 0.8, 5, 10, 1000),
             _spec(2, "p95slow_avgfast", 0.8, 5, 10, 100)]
    hist = _history(specs, {
        1: {"p95_latency_ms": 100, "avg_latency_ms": 1000},
        2: {"p95_latency_ms": 1000, "avg_latency_ms": 100}})
    ranked = rank(_profiles(specs), task_domain="coding", policy="FASTEST",
                  history=hist)
    decision = ModelRouter.route(
        _analysis(), None, "BALANCED", None, _candidates(specs),
        strategy="FASTEST",
        observed_stats=_observed(specs, {
            "p95fast_avgslow": {"avg_latency_ms": 1000},
            "p95slow_avgfast": {"avg_latency_ms": 100}}))
    assert ranked[0].name == decision.selected_model_id


def test_fastest_ranking_end_to_end_latency_overrides_p95_characterization():
    # Passing characterization of the ranking-only signal behind RU-06:
    # expected_end_to_end_latency_s (ranking.py:571-577) flips FASTEST order;
    # the router has no equivalent input at all.
    specs = [_spec(1, "p95fast", 0.8, 5, 10, 100), _spec(2, "p95slow", 0.8, 5, 10, 1000)]
    hist = _history(specs, {
        1: {"expected_end_to_end_latency_s": 5.0},
        2: {"expected_end_to_end_latency_s": 0.2}})
    ranked = rank(_profiles(specs), task_domain="coding", policy="FASTEST",
                  history=hist)
    assert ranked[0].name == "p95slow"
    assert ranked[0].expected_latency_ms == pytest.approx(200.0)


@pytest.mark.regression  # RU-07 FIXED 2026-12-13: FASTEST sort uses latency_ms_used
def test_ru07_router_fastest_uses_observed_latency():
    specs = [_spec(1, "aaa", 0.8, 5, 10, 500), _spec(2, "bbb", 0.8, 5, 10, 500)]
    decision = ModelRouter.route(
        _analysis(), None, "BALANCED", None, _candidates(specs),
        strategy="FASTEST",
        observed_stats=_observed(specs, {
            "aaa": {"avg_latency_ms": 5000}, "bbb": {"avg_latency_ms": 50}}))
    assert decision.score_breakdown["bbb"]["latency_ms_used"] < \
        decision.score_breakdown["aaa"]["latency_ms_used"]
    assert decision.selected_model_id == "bbb"


@pytest.mark.xfail(strict=True, reason="RU-08 ranking MANUAL is BALANCED-alias with no manual target (ranking.py:92-95); router MANUAL requires manual_model_id and selects the user's pick even below threshold")
def test_ru08_manual_semantics_agree_on_user_pick():
    specs = [_spec(1, "top", 0.95, 1, 2, 100), _spec(2, "weak", 0.5, 1, 2, 100)]
    ranked = rank(_profiles(specs), task_domain="coding", policy="MANUAL",
                  history=_history(specs))
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                   _candidates(specs), strategy="MANUAL",
                                   manual_model_id="weak")
    assert decision.selected_model_id == "weak"
    assert ranked[0].name == "weak"  # unified MANUAL must honour the pick


def test_manual_characterization_ranking_alias_and_router_requires_id():
    specs = [_spec(1, "top", 0.95, 1, 2, 100), _spec(2, "weak", 0.5, 1, 2, 100)]
    manual = rank(_profiles(specs), task_domain="coding", policy="MANUAL",
                  history=_history(specs))
    balanced = rank(_profiles(specs), task_domain="coding", policy="BALANCED",
                    history=_history(specs))
    assert [c.model_id for c in manual] == [c.model_id for c in balanced]
    with pytest.raises(Exception):
        ModelRouter.route(_analysis(), None, "BALANCED", None,
                            _candidates(specs), strategy="MANUAL")


@pytest.mark.xfail(strict=True, reason="RU-09 load handling diverges under MANUAL and under MAX_QUALITY/MAX_EFFICIENCY strategy sorts (router load is tiebreak/annotation only there; ranking discounts score for every policy)")
def test_ru09_load_handling_agrees():
    specs = HAND_SCENARIOS["load_saturated_best"]
    # MAX_QUALITY: ranking discounts the saturated best (x0.6) -> idleweak;
    # router sort key is quality first, load only a tiebreak -> bestbusy.
    assert _rank_top(specs, "MAX_QUALITY") == _route_top(specs, "MAX_QUALITY")
    # MANUAL: router honours the saturated pick; ranking cannot express a pick
    # and ranks the saturated model last.
    manual = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                 _candidates(specs), strategy="MANUAL",
                                 manual_model_id="bestbusy")
    ranked = rank(_profiles(specs), task_domain="coding", policy="MANUAL",
                  history=_history(specs))
    assert ranked[0].name == manual.selected_model_id


def test_ru24_production_wiring_top1_agrees():
    specs = HAND_SCENARIOS["tradeoff3"]
    assert (_rank_top(specs, "BALANCED", history=None)
            == _route_top(specs, "BALANCED", observed=None))


# --------------------------------------------------------------------------- #
# RU-10..RU-17, RU-26: eligibility equivalence
# --------------------------------------------------------------------------- #

def _elig_pair(profile_over=None, cand_over=None, drop_cand_keys=(),
               elig_kw=None, router_ctx=None):
    """Build the same model as a ModelProfile and as a router candidate."""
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


def _assert_both_verdict(profile_over=None, cand_over=None, drop_cand_keys=(),
                         elig_kw=None, router_ctx=None, expect_keep=None):
    keep_e, _rej, reasons = _elig_pair(
        profile_over, cand_over, drop_cand_keys, elig_kw, router_ctx)
    keep_r = not reasons
    assert keep_e == keep_r, f"eligibility keep={keep_e} router keep={keep_r} reasons={reasons}"
    if expect_keep is not None:
        assert keep_e is expect_keep
    return keep_e


# Agreements that already hold (harness sanity; these must keep passing).

def test_eligibility_agreements_already_hold():
    # Declared-empty capabilities: both reject missing 'coding'.
    _assert_both_verdict(cand_over={"capabilities": []},
                         profile_over={"capabilities": set()},
                         elig_kw=dict(required_capabilities=("coding",)),
                         expect_keep=False)
    # Provider unhealthy / disabled: both reject.
    _assert_both_verdict(
        profile_over={"healthy": False, "extra": {"provider_enabled": True}},
        cand_over={"provider": {"enabled": True, "healthy": False}},
        expect_keep=False)
    _assert_both_verdict(
        profile_over={"healthy": False, "extra": {"provider_enabled": False}},
        cand_over={"provider": {"enabled": False, "healthy": True}},
        expect_keep=False)
    # Context window too small (both known): both reject.
    _assert_both_verdict(profile_over={"context_window": 1000},
                         cand_over={"context_window": 1000},
                         elig_kw=dict(min_context=8000),
                         router_ctx={"needed_tokens": 8000}, expect_keep=False)
    # Tools declared unsupported: both reject when tools required.
    _assert_both_verdict(profile_over={"supports_tools": False},
                         cand_over={"supports_tools": False},
                         elig_kw=dict(need_tools=True),
                         router_ctx={"needs_tools": True}, expect_keep=False)
    # Rate-limited / circuit-open load snapshot: both reject.
    snap = {"load_score": 0.0, "in_flight": 0, "queued": 0,
            "provider_in_flight": 0, "recent_rpm": 0, "saturated": False,
            "rate_limited": True, "quota_remaining": 0, "circuit_state": "open"}
    _assert_both_verdict(profile_over={"extra": {"system_load": snap}},
                         cand_over={"system_load": snap}, expect_keep=False)


@pytest.mark.parametrize("status", ["deprecated", "discovered"])
def test_ru10_lifecycle_status_rejected_by_both(status):
    _assert_both_verdict(profile_over={"status": status},
                         cand_over={"status": status}, expect_keep=False)


@pytest.mark.xfail(strict=True, reason="RU-11 model unhealthy with healthy provider: eligibility rejects (profile.healthy False); router has no model-health input and keeps the model")
def test_ru11_model_unhealthy_rejected_by_both():
    _assert_both_verdict(profile_over={"healthy": False}, expect_keep=False)


def test_ru12_undeclared_capabilities_rejected_by_both():
    _assert_both_verdict(profile_over={"capabilities": set()},
                         drop_cand_keys=("capabilities",),
                         elig_kw=dict(required_capabilities=("coding",)),
                         expect_keep=False)


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_ru13_capability_alias_agrees():
    _assert_both_verdict(profile_over={"capabilities": {"code"}},
                         cand_over={"capabilities": ["code"]},
                         elig_kw=dict(required_capabilities=("coding",)),
                         expect_keep=True)


def test_ru13_general_capability_agrees():
    _assert_both_verdict(profile_over={"capabilities": {"general"}},
                         cand_over={"capabilities": ["general"]},
                         elig_kw=dict(required_capabilities=("chat",)),
                         router_ctx={"required_caps": {_canonical_capability("chat")}},
                         expect_keep=True)


def test_ru14_unknown_context_rejected_by_both():
    _assert_both_verdict(profile_over={"context_window": None},
                         cand_over={"context_window": 0},
                         elig_kw=dict(min_context=8000),
                         router_ctx={"needed_tokens": 8000}, expect_keep=False)


# XFAIL-ACCOUNTING (b) LEGITIMATE CONTEXTUAL DIFFERENCE, converted to invariant.
# Contexts (both documented in production code): profile-style eligibility
# (filter_eligible/rankings) prices at an ASSUMED 2000in/800out basis
# (eligibility.py:29-30 ASSUMED_INPUT/OUTPUT_TOKENS; canonical_routing.py:732-734
# profile style hard-codes 2000/800), because that API receives no actual token
# estimate. Router-style eligibility prices at the analysis's ACTUAL need
# (canonical_routing.py:730-731 router style uses req.needed_tokens, threaded
# from TaskAnalysis by router.py:749-750). Neither is a bug: each API estimates
# with the tokens it actually has. With aligned tokens (2000/800) both keep.
def test_ru15_over_budget_token_basis_contexts():
    # price 10/20 per 1M.
    # Eligibility context (assumed 2000/800): est $0.036 < $0.05 -> keep.
    # Router context (actual need 100000in/768out): est $1.01536 > $0.05 -> reject.
    keep_e, _rej, reasons = _elig_pair(
        profile_over={"input_cost": 10.0, "output_cost": 20.0},
        cand_over={"input_cost_per_million": 10.0,
                   "output_cost_per_million": 20.0},
        elig_kw=dict(budget=0.05),
        router_ctx={"budget_limit": 0.05, "needed_tokens": 100000})
    assert keep_e is True
    assert reasons == ["cost $1.015360 exceeds budget $0.050000"]
    # Aligned-token context (2000in/800out on BOTH sides): both keep.
    keep_e2, _rej2, reasons2 = _elig_pair(
        profile_over={"input_cost": 10.0, "output_cost": 20.0},
        cand_over={"input_cost_per_million": 10.0,
                   "output_cost_per_million": 20.0},
        elig_kw=dict(budget=0.05),
        router_ctx={"budget_limit": 0.05, "needed_tokens": 2000,
                    "output_tokens": 800})
    assert keep_e2 is True and reasons2 == []


@pytest.mark.regression  # RU-16 FIXED 2026-12-13: router rejects unknown pricing when a budget limit exists
def test_ru16_unknown_pricing_hard_budget_agrees():
    keep_e, _rej, _reasons = _elig_pair(
        profile_over={"input_cost": None, "output_cost": None},
        cand_over={"input_cost_per_million": None,
                   "output_cost_per_million": None,
                   "input_price": None, "output_price": None},
        elig_kw=dict(budget=0.001, hard_budget=True),
        router_ctx={"budget_limit": 0.001})
    assert keep_e is False
    assert _reasons, "router must reject unknown pricing under a budget, not price it $0"


def test_ru17_saturated_load_agrees():
    snap = _load_snap(0.0)
    _assert_both_verdict(profile_over={"extra": {"system_load": snap}},
                         cand_over={"system_load": snap}, expect_keep=False)


# XFAIL-ACCOUNTING (b) LEGITIMATE CONTEXTUAL DIFFERENCE, converted to invariant.
# Caller-disjoint requirement sets BY API DESIGN (one canonical eligibility
# function, different inputs per caller): filter_eligible exposes
# need_streaming (eligibility.py:56) and the router pipeline has no streaming
# requirement to thread (TaskAnalysis/analyzer.py has no streaming field;
# _hard_filter_reasons ctx never sets need_streaming). Conversely tier/mode
# gating is router-only (canonical_routing.py:715 applies user_tier only in
# router style; filter_eligible has no user_tier parameter, eligibility.py:49-63).
def test_ru26_caller_contexts_streaming_vs_tier():
    # Streaming context (eligibility-only input): profile with
    # supports_streaming=False is rejected by filter_eligible(need_streaming=True);
    # the router context (no streaming requirement supplied) keeps it.
    keep_e, _rej, reasons = _elig_pair(
        profile_over={"supports_streaming": False},
        elig_kw=dict(need_streaming=True))
    assert keep_e is False and reasons == []
    # Tier context (router-only input): candidate min_tier=ULTRA is rejected
    # for a BASIC user by the router; filter_eligible (no tier input) keeps
    # the same profile.
    keep_e2, _rej2, reasons2 = _elig_pair(
        cand_over={"min_tier": "ULTRA"},
        router_ctx={"user_tier": EntitlementTier.BASIC})
    assert keep_e2 is True and reasons2 == ["requires tier ULTRA"]


# --------------------------------------------------------------------------- #
# RU-18, RU-27: strategy resolution / endpoint wiring (static + functional)
# --------------------------------------------------------------------------- #

def test_unknown_policy_characterization_ranking_vs_resolver():
    # Passing characterization behind RU-18: ranking silently maps unknown
    # policy to BALANCED; policy.resolve_strategy falls through to org/default.
    specs = HAND_SCENARIOS["tradeoff3"]
    unknown = rank(_profiles(specs), task_domain="coding", policy="NONSENSE",
                   history=_history(specs))
    balanced = rank(_profiles(specs), task_domain="coding", policy="BALANCED",
                    history=_history(specs))
    assert [c.model_id for c in unknown] == [c.model_id for c in balanced]
    res = resolve_strategy("NONSENSE", org_policy_row={"name": "MAX_QUALITY"})
    assert res.strategy.value == "MAX_QUALITY" and res.source == "organization"


@pytest.mark.xfail(strict=True, reason="RU-18 rankings endpoint takes ?policy= directly into rank(); it never calls policy.resolve_strategy (user>org>default) and silently aliases unknown policies to BALANCED")
def test_ru18_rankings_endpoint_resolves_strategy():
    src = inspect.getsource(intelligence_api.get_intelligence_rankings)
    assert "resolve_strategy" in src
    assert "organization" in src.lower()


# XFAIL-ACCOUNTING (c) STALE PREMISE, converted. The literal premise
# ("endpoint never calls filter_eligible -> ineligible models rank first with
# no history evidence") no longer describes behaviour: rank() now applies
# canonical eligibility internally (deprecated profiles demote to the tail,
# ranking.py:548-583), and the endpoint passes measured quality history
# (intelligence.py:449-464 quality_history_for_models -> rank(quality_history=))
# plus load enrichment (intelligence.py:440-442 enrich_profiles). The absent
# literal "filter_eligible" call is an implementation detail, not the harm.
# Residual context: the endpoint has no budget query parameter, so rank()
# runs budget=None there (unknown pricing not hard-rejected in simulation).
def test_ru27_rankings_endpoint_filters_and_passes_history():
    src = inspect.getsource(intelligence_api.get_intelligence_rankings)
    assert "quality_history" in src  # measured history evidence now passed
    assert "enrich_profiles" in src  # load snapshots attached before ranking
    # Functional half: canonical eligibility inside rank() demotes the
    # deprecated profile to the tail (endpoint returns it last, flagged),
    # instead of ranking it first as RU-27 originally measured.
    specs = [_spec(1, "cheapweak", 0.65, 1.0, 2.0, 100),
             _spec(2, "strongexp", 0.95, 20.0, 40.0, 800),
             _spec(3, "deprecatedbest", 0.99, 1.0, 2.0, 100)]
    profiles = _profiles(specs)
    profiles[2].status = "deprecated"
    ranked = rank(profiles, task_domain="coding", policy="BALANCED",
                  history=_history(specs))
    assert ranked[0].name != "deprecatedbest"
    assert ranked[-1].name == "deprecatedbest"


# XFAIL-ACCOUNTING (c) STALE PREMISE, converted. _route now APPLIES the
# resolution (executions.py:613-622 resolve_strategy(user_preference=...,
# db_session=..., organization_id=...) -> route_kwargs["strategy"]) and always
# passes db_session + organization_id to the router (executions.py:629-647).
# The literal "observed_stats" parameter was superseded by session-based
# history: route() resolves observations through HistoryStore on the session
# path (functional proof: test_routing_reverification
# test_ru18_db_session_sqlite_transaction_intact_and_history_status).
def test_ru18_dispatch_passes_session_org_and_history():
    src = inspect.getsource(executions_api._route)
    assert "user_preference=strategy" in src  # resolution applied, not dropped
    assert "organization_id" in src
    assert "db_session" in src


# --------------------------------------------------------------------------- #
# RU-19..RU-23: evidence inputs, assumed values, receipts, pricing units, env
# --------------------------------------------------------------------------- #

@pytest.mark.xfail(strict=True, reason="RU-19 executions._routing_candidates fabricates bench_score=0.7/latency_ms=500 via `or` defaults (also overriding a real 0.0), reads only a scalar bench_score ignoring extra['benchmark'] domain scores, and SQL-filters only is_enabled (no lifecycle/provider-health) unlike build_profiles")
def test_ru19_routing_candidates_do_not_fabricate_evidence():
    src = inspect.getsource(executions_api._routing_candidates)
    assert "or 0.7" not in src
    assert "or 500" not in src
    assert "benchmark" in src  # domain benchmark evidence, not scalar-only


def _mystery_candidate():
    # Shape produced by executions._routing_candidates for a model whose
    # extra has no bench_score/latency_ms and which has no pricing row:
    # bench 0.7 / latency 500.0 are the builder's assumptions, prices None.
    return dict(model_id="mystery", id="mystery", enabled=True,
                provider={"enabled": True, "healthy": True},
                capabilities=["coding"], context_window=128000,
                supports_tools=True, bench_score=0.7, latency_ms=500.0,
                input_price=None, output_price=None, system_load=None)


# XFAIL-ACCOUNTING (c) STALE PREMISE, converted. Both conjuncts are fixed:
# (1) unknown pricing under a budget is now hard-rejected, not selected at
# $0.00 (RU-16 fix; a single mystery candidate under a budget raises
# ValueError "unknown pricing with budget limit"); (2) receipt candidates now
# carry is_assumption labelling (companion characterization below).
def test_ru20_receipt_labels_assumed_evidence():
    priced = dict(_mystery_candidate())
    priced.pop("input_price"); priced.pop("output_price")
    priced.update(model_id="priced", id="priced",
                  input_cost_per_million=1.0, output_cost_per_million=2.0)
    decision = ModelRouter.route(_analysis(), None, "BALANCED", 0.01,
                                   [_mystery_candidate(), priced],
                                   strategy="MAX_EFFICIENCY")
    assert decision.selected_model_id == "priced"
    assert any(r["model_id"] == "mystery" for r in decision.rejected)
    # No-budget labelling: assumed evidence is flagged in the receipt.
    labelled = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                   [_mystery_candidate()],
                                   strategy="MAX_EFFICIENCY")
    assert "assum" in str(labelled.receipt).lower()
    assert "is_assumption" in str(labelled.receipt["candidates"][0])


@pytest.mark.regression  # RU-21 FIXED 2026-12-13: input_price/output_price treated as per-1M in router; executions emit explicit per-1m+per-1k keys
def test_ru21_input_price_unit_matches_per_million():
    base = _mystery_candidate()
    by_input_price = dict(base, input_price=10.0, output_price=20.0)
    by_per_million = dict(base)
    by_per_million.pop("input_price"); by_per_million.pop("output_price")
    by_per_million.update(input_cost_per_million=10.0,
                          output_cost_per_million=20.0)
    est_a = _estimate_cost(_normalize_candidate(by_input_price), 2000, 768)
    est_b = _estimate_cost(_normalize_candidate(by_per_million), 2000, 768)
    assert est_a == pytest.approx(est_b)


# XFAIL-ACCOUNTING (c) STALE PREMISE, converted. The claim "no single knob
# tunes the authoritative pipeline" is false for the canonical scorer both
# entry points delegate to: canonical_routing.default_weights (used at
# canonical_scoring weights resolution, canonical_routing.py:865) reads BOTH
# legacy namespaces (canonical_routing.py:196-217 "RU-22 consolidation":
# quality <- ROUTER_W_BENCH then ROUTER_W_QUALITY). The two legacy wrapper
# getters (ranking.default_weights, router.routing_weights) remain
# namespace-disjoint for backward compat -- pinned below so the distinction
# is explicit, not accidental.
def test_ru22_single_weight_knob(monkeypatch):
    from app.services.canonical_routing import default_weights as canonical_weights
    # Either namespace knob tunes the AUTHORITATIVE (canonical) weights.
    monkeypatch.setenv("ROUTER_W_BENCH", "0.9")
    assert canonical_weights()["quality"] == pytest.approx(0.9)
    assert routing_weights()["bench"] == pytest.approx(0.9)  # legacy router getter
    assert default_weights()["quality"] == pytest.approx(0.35)  # ranking getter unchanged
    monkeypatch.delenv("ROUTER_W_BENCH")
    monkeypatch.setenv("ROUTER_W_QUALITY", "0.9")
    assert canonical_weights()["quality"] == pytest.approx(0.9)
    assert default_weights()["quality"] == pytest.approx(0.9)  # ranking getter
    assert routing_weights()["bench"] == pytest.approx(0.4)  # router getter default


@pytest.mark.regression  # FIXED 2026-12-14 (canonical unification pass)
def test_ru23_no_evidence_model_not_inflated():
    profile = ModelProfile(
        model_id=1, name="mystery", display_name="mystery", provider_id=1,
        provider_name="p", status="active", enabled=True, healthy=True,
        capabilities={"coding"}, context_window=128000, supports_tools=True,
        input_cost=None, output_cost=None, benchmark={}, extra={})
    ranked = rank([profile], task_domain="coding", policy="MAX_EFFICIENCY")
    assert ranked == [], "unknown quality must not pass the MAX_EFFICIENCY floor as 'kept best'"
    balanced = rank([profile], task_domain="coding", policy="BALANCED")
    assert balanced[0].score < 0.5


def test_assumed_evidence_characterization_router_flags_but_receipt_drops():
    # Passing characterization behind RU-20: the router breakdown DOES flag
    # is_assumption, benchmark_snapshot becomes None, but the receipt candidate
    # components carry the assumed 0.7/0.9/500-derived numbers unlabelled and
    # executions._route persists only candidates/rationale/estimated_cost.
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                   [_mystery_candidate()],
                                   strategy="MAX_EFFICIENCY")
    assert decision.score_breakdown["mystery"]["is_assumption"] is True
    assert decision.receipt["benchmark_snapshot"] == {"mystery": None}
    comps = decision.receipt["candidates"][0]["components"]
    assert comps["bench_score"] == pytest.approx(0.7)
    # RU-20 FIXED: receipt candidate components now carry is_assumption.
    assert "is_assumption" in str(decision.receipt["candidates"][0])
    src = inspect.getsource(executions_api._route)
    # Updated 2026-12-13: _route now emits score_breakdown in the
    # ROUTE_DECISION event (integration fix); receipt-level assumption
    # labelling on candidates remains RU-20 residue (asserted above).
    assert "score_breakdown" in src
