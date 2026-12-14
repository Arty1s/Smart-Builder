"""Final reverification probes for the canonical routing pipeline (audit-only).

Verifies the post-unification claim that ``ranking.rank()`` and
``ModelRouter.route()`` delegate to one engine
(``app/services/canonical_routing.py``), with identical-evidence equivalence,
hand-recomputed scoring/feedback math, and a regression hunt over the
canonical adapters.  Genuine remaining defects are ``xfail(strict=True)``
with the precise context difference named; passing tests pin measured
correct behaviour.  No production code is changed by this suite.

Evidence builders are reused from
``tests.test_routing_consistency_probe`` (hand scenarios, random grid seed
``20261213``, token basis 2000in/768out aligned) and, for DB feedback,
``tests.test_feedback_learning``.
"""

from __future__ import annotations

import os
import random

import pytest

from app.services.canonical_routing import (
    CandidateEvidence,
    canonical_eligibility,
    canonical_scoring,
    decide_manual,
    manual_eligibility,
    normalize_from_candidate,
    normalize_from_profile,
)
from app.services.eligibility import filter_eligible
from app.services.model_profile import ModelProfile
from app.services.ranking import rank
from app.services.router import (
    ManualModelRejected,
    ModelRouter,
    _hard_filter_reasons,
    _normalize_candidate,
)
from tests.test_routing_consistency_probe import (
    HAND_SCENARIOS,
    POLICIES,
    _analysis,
    _candidates,
    _elig_pair,
    _history,
    _observed,
    _profiles,
    _rank_top,
    _spec,
    _route_legacy_top,
    _route_top,
)
from tests.test_feedback_learning import (
    _analysis as _fb_analysis,
    _cand as _fb_cand,
    _seed_org_user_exec,
)

_ENV_KEYS = [
    "ROUTER_W_QUALITY", "ROUTER_W_TASK_FIT", "ROUTER_W_COST", "ROUTER_W_SPEED",
    "ROUTER_W_RELIABILITY", "ROUTER_W_AVAILABILITY", "ROUTER_W_BENCH",
    "ROUTER_W_OBSERVED", "ROUTER_W_LAT", "ROUTER_W_SPEED",
    "MAX_EFFICIENCY_QUALITY_THRESHOLD", "ROUTER_MIN_SAMPLES",
]


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _ev(mid, name, q, *, ic=5.0, oc=10.0, rel=0.9, lat=500.0, n=30):
    return CandidateEvidence(
        model_id=name, model_id_int=mid, name=name, quality=q, task_fit=q,
        reliability=rel, latency_ms=lat, input_cost_per_1m=ic,
        output_cost_per_1m=oc, pricing_known=True, observed_n=n,
        status="active", enabled=True, healthy=True, provider_enabled=True,
        capabilities={"coding"}, context_window=128000, supports_tools=True,
    )


def _ranked(specs, policy, **kw):
    kw.setdefault("history", _history(specs))
    return rank(_profiles(specs), task_domain="coding", policy=policy,
                input_tokens=2000, expected_output_tokens=768, **kw)


# --------------------------------------------------------------------------- #
# 1. Equivalence landscape (identical evidence)
# --------------------------------------------------------------------------- #

def test_landscape_hand_identical_evidence_32_of_32():
    func = prod = legacy = 0
    per_policy = {p: 0 for p in POLICIES}
    for specs in HAND_SCENARIOS.values():
        for policy in POLICIES:
            agree = _rank_top(specs, policy) == _route_top(specs, policy)
            func += agree
            per_policy[policy] += agree
            # "prod"/"legacy" rows simulate the OLD probe wiring
            # (rank history=None vs route observed=None / legacy profile);
            # they are approximations of wiring, not current prod wiring.
            prod += (_rank_top(specs, policy, history=None)
                     == _route_top(specs, policy, observed=None))
            legacy += (_rank_top(specs, policy, history=None)
                       == _route_legacy_top(specs, policy))
    assert func == 32  # audit baseline 22/32, reverification 26/32
    assert per_policy == {p: 8 for p in POLICIES}
    assert (prod, legacy) == (28, 27)


def test_landscape_random_grid_identical_evidence_240_of_240():
    rng = random.Random(20261213)
    func = {p: 0 for p in POLICIES}
    for _trial in range(60):
        specs = [
            _spec(i + 1, f"m{i + 1}", round(rng.uniform(0.45, 0.98), 3),
                  round(rng.uniform(0.5, 20), 2), round(rng.uniform(1, 60), 2),
                  rng.choice([100, 250, 500, 1000, 2500, 5000]),
                  succ=round(rng.uniform(0.5, 0.99), 3))
            for i in range(4)
        ]
        for policy in POLICIES:
            func[policy] += _rank_top(specs, policy) == _route_top(specs, policy)
    assert func == {p: 60 for p in POLICIES}  # audit baseline 165/240


def test_ru01_agreement_now_holds_but_winner_is_c_not_a():
    # Old probe expected router-legacy winner "a"; canonical BALANCED is the
    # ranking-weighted formula, so BOTH now pick "c". Agreement holds; the
    # xfail in the predecessor suite is stale on the winner name, not on
    # equivalence.
    specs = HAND_SCENARIOS["allbelow_eachother"]
    assert _rank_top(specs, "BALANCED") == _route_top(specs, "BALANCED") == "c"


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_ru06_fastest_latency_source_still_diverges():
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


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_fastest_e2e_override_router_ignores():
    specs = [_spec(1, "p95fast", 0.8, 5, 10, 100),
             _spec(2, "p95slow", 0.8, 5, 10, 1000)]
    hist = _history(specs, {
        1: {"expected_end_to_end_latency_s": 5.0},
        2: {"expected_end_to_end_latency_s": 0.2}})
    ranked = rank(_profiles(specs), task_domain="coding", policy="FASTEST",
                  history=hist)
    assert ranked[0].name == "p95slow"
    cands = _candidates(specs)
    for c in cands:
        c["expected_end_to_end_latency_s"] = 5.0 if c["model_id"] == "p95fast" else 0.2
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None, cands,
                                 strategy="FASTEST", observed_stats=_observed(specs))
    assert decision.selected_model_id == ranked[0].name


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_score_parity_without_explicit_candidate_status():
    specs = HAND_SCENARIOS["tradeoff3"]
    ranked = {c.name: c.score for c in _ranked(specs, "BALANCED")}
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                 _candidates(specs), strategy="BALANCED",
                                 observed_stats=_observed(specs))
    routed = {c.model_id: c.score for c in decision.candidates}
    assert routed == pytest.approx(ranked)


def test_score_parity_holds_when_candidate_status_is_explicit():
    # Context diff isolated: same fixtures + status='active' on candidates
    # makes route scores bit-identical to rank on tradeoff3 BALANCED.
    specs = HAND_SCENARIOS["tradeoff3"]
    ranked = {c.name: c.score for c in _ranked(specs, "BALANCED")}
    cands = _candidates(specs)
    for c in cands:
        c["status"] = "active"
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None, cands,
                                 strategy="BALANCED", observed_stats=_observed(specs))
    routed = {c.model_id: c.score for c in decision.candidates}
    assert routed == pytest.approx(ranked)


# XFAIL-ACCOUNTING (b) LEGITIMATE CONTEXTUAL DIFFERENCE, converted to invariant.
# Different *parameter*, by API signature: route() takes a caller profile whose
# quality threshold is PROFILE_THRESHOLDS[profile] (router.py:172-177:
# ECONOMY/SPEED=0.50, BALANCED=0.60, QUALITY=0.80); rank() has NO profile or
# threshold parameter (ranking.py:513-528) and applies its fixed bench<0.60
# demotion for every policy (ranking.py:578-580). With the aligned
# profile=BALANCED (threshold 0.60) both entry points agree -- the divergence
# exists only when the route caller deliberately supplies a lower-threshold
# profile, an input rank() callers cannot express.
def test_profile_threshold_context_invariant():
    specs = [_spec(1, "fast57", 0.57, 0.5, 1, 100),
             _spec(2, "slow90", 0.9, 20, 40, 800)]
    assert _rank_top(specs, "FASTEST") == "slow90"
    economy = ModelRouter.route(_analysis(), None, "ECONOMY", None,
                                 _candidates(specs), strategy="FASTEST",
                                 observed_stats=_observed(specs))
    assert economy.selected_model_id == "fast57"
    balanced = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                  _candidates(specs), strategy="FASTEST",
                                  observed_stats=_observed(specs))
    assert balanced.selected_model_id == "slow90"


# XFAIL-ACCOUNTING (b) LEGITIMATE CONTEXTUAL DIFFERENCE, converted to invariant.
# Different API contracts for the same evidence: rank() is an ORDERING API --
# it always returns the full ordered list with below-threshold models demoted
# to the tail (ranking.py:615-623 eligible-then-ineligible concatenation),
# because its production caller (GET /intelligence/rankings,
# intelligence.py:536-555) must render every row with pick labels. route() is
# a SELECTION API -- with no eligible model it raises ValueError instead of
# silently binding execution to a below-threshold model (dispatch fails
# loudly, cf. executions ND-5). Pick-parity is therefore not the contract;
# pinned tops below are the measured ordering per policy.
def test_all_below_threshold_rank_returns_route_raises():
    specs = [_spec(1, "a50", 0.5, 0.5, 1, 100),
             _spec(2, "b55", 0.55, 5, 10, 400)]
    expected_rank_top = {"BALANCED": "a50", "MAX_QUALITY": "b55",
                         "MAX_EFFICIENCY": "b55", "FASTEST": "a50"}
    for policy in POLICIES:
        ranked = rank(_profiles(specs), task_domain="coding", policy=policy,
                      history=_history(specs), input_tokens=2000,
                      expected_output_tokens=768)
        assert [c.name for c in ranked] and ranked[0].name == expected_rank_top[policy]
        assert _route_top(specs, policy) == "ERR:no-eligible"


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_fastest_no_latency_guard_router_defeated():
    specs = [_spec(1, "cheapweak", 0.61, 5, 10, 5000),
             _spec(2, "strongexp", 0.95, 6, 12, 100)]
    ranked_top = _rank_top(specs, "FASTEST", history=None)
    cands = _candidates(specs)
    for c in cands:
        c.pop("latency_ms", None)
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None, cands,
                                 strategy="FASTEST")
    assert decision.selected_model_id == ranked_top


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_max_quality_breakdown_qc_disagrees_with_sort_no_observed():
    specs = HAND_SCENARIOS["reliability_split"]
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                 _candidates(specs), strategy="MAX_QUALITY")
    qc_top = max(decision.score_breakdown.items(),
                 key=lambda kv: kv[1]["quality_combined"])[0]
    assert qc_top == decision.selected_model_id


@pytest.mark.xfail(strict=True, reason="MANUAL (RU-08): rank() has no manual_model_id parameter at all; MANUAL is a BALANCED alias and weak (bench .50) is demoted by the <0.60 hack. Route MANUAL honours the pick via hard_ok threshold bypass. Endpoint mitigates (no fake pick without ?model_id=) but rank() itself cannot express equivalence.")
def test_manual_rank_cannot_honour_pick():
    specs = [_spec(1, "top", 0.95, 1, 2, 100),
             _spec(2, "weak", 0.5, 1, 2, 100)]
    ranked = rank(_profiles(specs), task_domain="coding", policy="MANUAL",
                  history=_history(specs))
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                 _candidates(specs), strategy="MANUAL",
                                 manual_model_id="weak")
    assert decision.selected_model_id == "weak"
    assert ranked[0].name == "weak"


@pytest.mark.regression  # FIXED 2026-12-14 (canonical unification pass)
def test_ru23_no_evidence_still_inflated():
    profile = ModelProfile(
        model_id=1, name="mystery", display_name="mystery", provider_id=1,
        provider_name="p", status="active", enabled=True, healthy=True,
        capabilities={"coding"}, context_window=128000, supports_tools=True,
        input_cost=None, output_cost=None, benchmark={}, extra={})
    balanced = rank([profile], task_domain="coding", policy="BALANCED")
    assert balanced[0].score < 0.5
    eff = rank([profile], task_domain="coding", policy="MAX_EFFICIENCY")
    assert eff == []


# --------------------------------------------------------------------------- #
# 2. Math spot-checks (hand-recomputed; no canonical helpers called for the
#    expected values)
# --------------------------------------------------------------------------- #

def _hand_tradeoff3_balanced_scores():
    specs = [("m1", 0.9, 10, 30, 500), ("m2", 0.6, 1, 4, 100), ("m3", 0.75, 5, 15, 250)]
    retry = min(3.0, 1.0 / max(0.9, 0.35))  # success 0.9 for all three
    costs = [(2000 / 1_000_000 * ic + 768 / 1_000_000 * oc) * retry
             for _, _, ic, oc, _ in specs]
    cheapest = min(costs)
    fastest = min(s[4] for s in specs)
    # dedupe: quality==task_fit -> task_fit weight 0.20 halved to 0.10;
    # raw sum 0.90, renormalized below.
    w = {"quality": 0.35, "task_fit": 0.10, "cost": 0.20, "speed": 0.10,
         "reliability": 0.10, "availability": 0.05}
    total = sum(w.values())
    w = {k: v / total for k, v in w.items()}
    scores = {}
    for (name, q, _ic, _oc, lat), cost in zip(specs, costs):
        units = {"quality": q, "task_fit": q, "cost": cheapest / cost,
                 "speed": fastest / lat, "reliability": 0.9, "availability": 1.0}
        # all factors present, confidence 1 (n=30), missing 0 -> penalty 0; no load.
        scores[name] = sum(w[k] * units[k] for k in w)
    return scores, costs


def test_hand_math_tradeoff3_balanced_rank():
    expected, costs = _hand_tradeoff3_balanced_scores()
    ranked = _ranked(HAND_SCENARIOS["tradeoff3"], "BALANCED")
    assert {c.name: c.expected_cost for c in ranked} == pytest.approx(
        {"m1": costs[0], "m2": costs[1], "m3": costs[2]})
    assert {c.name: c.score for c in ranked} == pytest.approx(expected)
    for c in ranked:  # cost_unit = cheapest/cost (no budget)
        assert c.components["cost"] == pytest.approx(
            min(costs) / c.expected_cost)


def test_hand_math_tradeoff3_balanced_route_with_status():
    expected, _ = _hand_tradeoff3_balanced_scores()
    specs = HAND_SCENARIOS["tradeoff3"]
    cands = _candidates(specs)
    for c in cands:
        c["status"] = "active"
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None, cands,
                                 strategy="BALANCED", observed_stats=_observed(specs))
    assert {c.model_id: c.score for c in decision.candidates} == pytest.approx(expected)


def test_hand_math_load_inflation_multiplier_and_availability():
    specs = [_spec(1, "A", 0.9, 1, 2, 100, load=0.5),
             _spec(2, "B", 0.7, 2, 4, 300, load=0.5)]
    ranked = {c.name: c for c in rank(
        _profiles(specs), task_domain="coding", policy="BALANCED",
        history=_history(specs), input_tokens=2000, expected_output_tokens=768)}
    # Hand: load 0.5 -> inflation 1+2*(1-.5)=2.0 (latencies 200/600);
    # availability (0.3+0.7*.5)=0.65; final multiplier 0.6+0.4*.5=0.8.
    retry = 1.0 / 0.9
    costs = {"A": (2000e-6 * 1 + 768e-6 * 2) * retry,
             "B": (2000e-6 * 2 + 768e-6 * 4) * retry}
    assert ranked["A"].expected_latency_ms == pytest.approx(200.0)
    assert ranked["B"].expected_latency_ms == pytest.approx(600.0)
    assert ranked["A"].components["load_latency_inflation"] == pytest.approx(2.0)
    assert ranked["A"].components["availability"] == pytest.approx(0.65)
    w_total = 0.35 + 0.10 + 0.20 + 0.10 + 0.10 + 0.05
    w = {k: v / w_total for k, v in
         {"quality": 0.35, "task_fit": 0.10, "cost": 0.20, "speed": 0.10,
          "reliability": 0.10, "availability": 0.05}.items()}
    cheapest = min(costs.values())
    for name, q, lat in (("A", 0.9, 200.0), ("B", 0.7, 600.0)):
        units = {"quality": q, "task_fit": q, "cost": cheapest / costs[name],
                 "speed": 200.0 / lat, "reliability": 0.9, "availability": 0.65}
        expected = (sum(w[k] * units[k] for k in w)) * 0.8
        assert ranked[name].score == pytest.approx(expected)


def test_hand_math_uncertainty_penalty_decay():
    e = CandidateEvidence(
        model_id="x", name="x", quality=0.8, task_fit=0.8, reliability=None,
        latency_ms=None, input_cost_per_1m=None, output_cost_per_1m=None,
        pricing_known=False, observed_n=10, status="active", enabled=True,
        healthy=True, provider_enabled=True)
    scored = canonical_scoring([e], policy="BALANCED")[0]
    # Hand: present quality/task_fit/availability -> missing 3/6=0.5.
    # confidence = 10/30. raw = -(0.10*0.5 + 0.05*(1-1/3)) = -0.08333;
    # cap 0.12 not binding; decay 1/(1+10/10)=0.5 -> penalty -0.041667.
    hand_penalty = max(-(0.10 * 0.5 + 0.05 * (1 - 10 / 30)), -0.12) / (1 + 10 / 10)
    assert scored.components["uncertainty_penalty"] == pytest.approx(hand_penalty)
    assert scored.components["missing_component_ratio"] == pytest.approx(0.5)
    # Dedupe halving then renormalize over present weights only:
    wq, wt, wa = 0.35 / 0.90, 0.10 / 0.90, 0.05 / 0.90
    base = (wq * 0.8 + wt * 0.8 + wa * 1.0) / (wq + wt + wa)
    assert scored.score == pytest.approx(base + hand_penalty)


def test_hand_math_max_quality_combined_0571_0429():
    specs = HAND_SCENARIOS["reliability_split"]
    qc = {"reliable": 0.571 * 0.75 + 0.429 * 0.99,
          "flaky": 0.571 * 0.85 + 0.429 * 0.40}
    assert qc["reliable"] > qc["flaky"]  # 0.8530 > 0.6569 hand-computed
    assert _rank_top(specs, "MAX_QUALITY") == "reliable"
    assert _route_top(specs, "MAX_QUALITY") == "reliable"


def test_hand_math_max_efficiency_floor_is_max_env_profile():
    # floor = max(efficiency_quality_threshold() [env, default 0.55],
    #             profile_quality_threshold or 0)
    e57a, e90a = _ev(1, "q57", 0.57, ic=0.5, oc=1.0), _ev(2, "q90", 0.9, ic=20, oc=40)
    assert [e.name for e in canonical_scoring(
        [e57a, e90a], policy="MAX_EFFICIENCY", profile_quality_threshold=0.6)] == ["q90"]
    e57b, e90b = _ev(1, "q57", 0.57, ic=0.5, oc=1.0), _ev(2, "q90", 0.9, ic=20, oc=40)
    assert [e.name for e in canonical_scoring(
        [e57b, e90b], policy="MAX_EFFICIENCY")][0] == "q57"  # floor 0.55, cheapest wins


def test_hand_math_max_efficiency_env_threshold_raises_floor(monkeypatch):
    monkeypatch.setenv("MAX_EFFICIENCY_QUALITY_THRESHOLD", "0.7")
    e57, e90 = _ev(1, "q57", 0.57, ic=0.5, oc=1.0), _ev(2, "q90", 0.9, ic=20, oc=40)
    # max(0.7 env, 0.6 profile) = 0.7 -> q57 excluded despite profile 0.6
    assert [e.name for e in canonical_scoring(
        [e57, e90], policy="MAX_EFFICIENCY", profile_quality_threshold=0.6)] == ["q90"]


def test_hand_math_fastest_no_evidence_guard_rank_only():
    # Hand rule: no latency anywhere -> order by score, never by cost tiebreak.
    specs = [_spec(1, "cheapweak", 0.61, 5, 10, 5000),
             _spec(2, "strongexp", 0.95, 6, 12, 100)]
    ranked = rank(_profiles(specs), task_domain="coding", policy="FASTEST",
                  history=None)
    assert ranked[0].expected_latency_ms is None
    assert ranked[0].name == "strongexp"  # score order (guard), not cheapest


# --------------------------------------------------------------------------- #
# 3. Feedback learning
# --------------------------------------------------------------------------- #

def test_feedback_blend_math_and_single_fake_cannot_flip_direct():
    incumbent, challenger = _ev(1, "incumbent", 0.9), _ev(2, "challenger", 0.8)
    # Single fake 5-star producer output: kind weight 1 -> raw 1.0,
    # confidence 1/(1+3)=0.25 -> blend weight 0.6*0.25=0.15.
    scored = canonical_scoring(
        [incumbent, challenger], policy="BALANCED",
        quality_history={2: {"raw_score": 1.0, "confidence": 0.25}})
    by_name = {e.name: e for e in scored}
    assert by_name["challenger"].components["quality"] == pytest.approx(
        (1 - 0.15) * 0.8 + 0.15 * 1.0)  # 0.83
    # Side effect pinned: blending quality away from task_fit breaks the
    # quality==task_fit equality, so dedupe halving no longer fires for the
    # blended candidate (task_fit weight stays full 0.20 pre-normalization).
    assert by_name["challenger"].components["dedupe_adjusted"] is False
    assert by_name["incumbent"].components["dedupe_adjusted"] is True
    assert scored[0].name == "incumbent"  # 0.9389 vs 0.8905 hand-checked


def test_feedback_blend_confidence_cap_weight_point_six():
    scored = canonical_scoring([_ev(1, "m", 0.9)], policy="BALANCED",
                               quality_history={1: {"raw_score": 0.0, "confidence": 1.0}})
    assert scored[0].components["quality"] == pytest.approx((1 - 0.6) * 0.9)


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_feedback_no_bench_low_confidence_cannot_beat_measured():
    measured = _ev(1, "measured", 0.9)
    ghost = _ev(2, "ghost", None)
    ghost.task_fit = None
    scored = canonical_scoring(
        [measured, ghost], policy="BALANCED",
        quality_history={2: {"raw_score": 1.0, "confidence": 0.25}})
    assert scored[0].name == "measured"


def test_feedback_producer_math_single_user_rating_shrinkage(db_session):
    from app.services.feedback import quality_history, record_quality_feedback
    record_quality_feedback(db_session, execution_id=1, model_id=301,
                            domain="code", outcome_kind="user", success=True,
                            user_rating=5)
    q = quality_history(db_session, 301)
    # Hand: kind weight 1.0, fresh decay ~1 -> weight_sum 1.0, raw 1.0,
    # confidence 1/(1+3)=0.25, shrunk score (1*1 + 2*0.55)/3 = 0.70.
    assert q["raw_score"] == pytest.approx(1.0)
    assert q["confidence"] == pytest.approx(0.25)
    assert q["quality_score"] == pytest.approx(0.70)


def test_feedback_provider_error_storm_cannot_lower_quality(db_session):
    from app.services.feedback import quality_history, record_outcome, record_quality_feedback
    record_quality_feedback(db_session, execution_id=1, model_id=302,
                            domain="code", outcome_kind="validation", success=True)
    before = quality_history(db_session, 302)
    for _ in range(30):
        record_outcome(db_session, execution_id=1, model_id=302, domain="code",
                       success=False, cost=0.1, latency_ms=900, provider_error=True)
    after = quality_history(db_session, 302)
    assert after["raw_score"] == pytest.approx(before["raw_score"])
    assert after["n_evidence"] == before["n_evidence"] == 1
    assert after["confidence"] == pytest.approx(before["confidence"])


def test_feedback_regeneration_only_excluded(db_session):
    from app.services.feedback import quality_history, record_quality_feedback
    record_quality_feedback(db_session, execution_id=1, model_id=303,
                            domain="code", outcome_kind="user", success=True,
                            regenerated=True)  # no rating, no acceptance verdict
    record_quality_feedback(db_session, execution_id=1, model_id=303,
                            domain="code", outcome_kind="user", success=True,
                            corrected=True)
    q = quality_history(db_session, 303)
    assert q["n_evidence"] == 0 and q["raw_score"] is None


def test_feedback_org_scoping_direct(db_session):
    from tests.test_feedback_learning import _seed_org_user_exec as seed
    from app.services.feedback import quality_history, record_quality_feedback
    org1, _u1, ex1 = seed(db_session, "final-org1")
    _org2, _u2, ex2 = seed(db_session, "final-org2")
    record_quality_feedback(db_session, execution_id=ex1.id, model_id=304,
                            domain="code", outcome_kind="validation", success=True)
    record_quality_feedback(db_session, execution_id=ex2.id, model_id=304,
                            domain="code", outcome_kind="validation", success=False)
    assert quality_history(db_session, 304, organization_id=org1.id)["raw_score"] == pytest.approx(1.0)
    assert quality_history(db_session, 304, organization_id=org1.id)["n_evidence"] == 1
    # Rows whose execution belongs to no org are invisible under org scoping:
    record_quality_feedback(db_session, execution_id=999999, model_id=304,
                            domain="code", outcome_kind="validation", success=False)
    assert quality_history(db_session, 304, organization_id=org1.id)["n_evidence"] == 1


def test_feedback_single_fake_5star_route_cannot_flip_incumbent(db_session):
    from app.services.feedback import record_quality_feedback
    from app.services.router import ModelRouter
    org, user, ex = _seed_org_user_exec(db_session, "final-single")
    record_quality_feedback(db_session, execution_id=ex.id, model_id=202,
                            domain="software", outcome_kind="user", success=True,
                            user_rating=5)
    cands = [_fb_cand(201, "benchking", 0.90), _fb_cand(202, "steady", 0.80)]
    learned = ModelRouter.route(_fb_analysis(), [], "BALANCED", None,
                                [dict(c) for c in cands], strategy="BALANCED",
                                db_session=db_session, organization_id=org.id,
                                user_id=user.id)
    assert learned.selected_model_id == "benchking"
    bd = learned.score_breakdown["steady"]
    assert bd["quality_history_score"] == pytest.approx(1.0)
    assert bd["quality_history_confidence"] == pytest.approx(0.25)


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_feedback_provider_error_storm_route(db_session):
    from app.services.feedback import record_outcome
    from app.services.router import ModelRouter
    org, user, ex = _seed_org_user_exec(db_session, "final-perr")
    for _ in range(20):
        record_outcome(db_session, execution_id=ex.id, model_id=211,
                       domain="software", success=False, cost=0.1,
                       latency_ms=900, provider_error=True)
    cands = [_fb_cand(211, "benchking", 0.90), _fb_cand(212, "steady", 0.80)]
    learned = ModelRouter.route(_fb_analysis(), [], "BALANCED", None, cands,
                                strategy="BALANCED", db_session=db_session,
                                organization_id=org.id, user_id=user.id)
    assert learned.selected_model_id == "benchking"
    assert learned.score_breakdown["benchking"]["quality_history_score"] is None


@pytest.mark.regression  # FD-5 FIXED 2026-12-13: no org context -> no quality history borrowed
def test_feedback_no_org_route_leaks_cross_org(db_session):
    from app.services.feedback import record_quality_feedback
    from app.services.router import ModelRouter
    _org, _user, _ex = _seed_org_user_exec(db_session, "final-leak-owner")
    other_org_owner_ex = _ex
    for _ in range(6):
        record_quality_feedback(db_session, execution_id=other_org_owner_ex.id,
                                model_id=221, domain="software",
                                outcome_kind="acceptance", success=False, accepted=False)
    cands = [_fb_cand(221, "benchking", 0.90), _fb_cand(222, "steady", 0.80)]
    learned = ModelRouter.route(_fb_analysis(), [], "BALANCED", None, cands,
                                strategy="BALANCED", db_session=db_session)
    assert learned.selected_model_id == "benchking"
    assert learned.score_breakdown["benchking"]["quality_history_score"] is None


def test_affinity_producer_bounds_and_parsimony(db_session):
    from app.services.feedback import record_quality_feedback, user_affinity
    org, user, ex = _seed_org_user_exec(db_session, "final-aff")
    other_org, other_user, other_ex = _seed_org_user_exec(db_session, "final-aff-other")
    # Other user's love is invisible to this user:
    for _ in range(3):
        record_quality_feedback(db_session, execution_id=other_ex.id, model_id=401,
                                domain="code", outcome_kind="acceptance",
                                success=True, accepted=True)
    assert user_affinity(db_session, user.id, 401)["affinity"] is None
    # Single own event -> None (no inference); two accepts -> 1.0
    record_quality_feedback(db_session, execution_id=ex.id, model_id=401,
                            domain="code", outcome_kind="acceptance",
                            success=True, accepted=True)
    assert user_affinity(db_session, user.id, 401)["affinity"] is None
    record_quality_feedback(db_session, execution_id=ex.id, model_id=401,
                            domain="code", outcome_kind="acceptance",
                            success=True, accepted=True)
    assert user_affinity(db_session, user.id, 401)["affinity"] == pytest.approx(1.0)
    assert org.id is not None and other_user.id is not None


def test_affinity_canonical_bounded_for_producer_range():
    base = canonical_scoring([_ev(1, "m", 0.8)], policy="BALANCED")[0].score
    lo = canonical_scoring([_ev(1, "m", 0.8)], policy="BALANCED",
                           user_affinity={1: 0.0})[0].score
    hi = canonical_scoring([_ev(1, "m", 0.8)], policy="BALANCED",
                           user_affinity={1: 1.0})[0].score
    # Hand: multiplier 1 + 0.10*(aff-0.5) -> x0.95 / x1.05, the claimed bound.
    assert lo == pytest.approx(base * 0.95)
    assert hi == pytest.approx(base * 1.05)


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_affinity_direct_canonical_unbounded():
    base = canonical_scoring([_ev(1, "m", 0.8)], policy="BALANCED")[0].score
    boosted = canonical_scoring([_ev(1, "m", 0.8)], policy="BALANCED",
                                user_affinity={1: 10.0})[0].score
    assert boosted <= base * 1.05 + 1e-9


# --------------------------------------------------------------------------- #
# 4. Regression hunt in canonical adapters
# --------------------------------------------------------------------------- #

def _prod_shape_cand(mid, name, bench):
    """Exactly the executions._routing_candidates emission shape."""
    return {
        "model_id": name, "id": name, "_model_db_id": mid, "enabled": True,
        "provider": {"enabled": True, "healthy": True},
        "capabilities": ["coding"], "context_window": 128000,
        "supports_tools": True, "bench_score": bench, "latency_ms": 500,
        "input_price": 1.0, "input_cost_per_1m": 1.0,
        "input_cost_per_1k_tokens": 0.001,
        "output_price": 2.0, "output_cost_per_1m": 2.0,
        "output_cost_per_1k_tokens": 0.002,
        "system_load": None, "is_mock": False,
    }


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_prod_shape_model_id_int_recovery():
    ev = normalize_from_candidate(_normalize_candidate(_prod_shape_cand(201, "benchking", 0.9)))
    assert ev.model_id_int == 201


def test_test_shape_model_id_int_recovery_control():
    ev = normalize_from_candidate(_normalize_candidate(_fb_cand(201, "benchking", 0.9)))
    assert ev.model_id_int == 201


def test_prod_shape_feedback_control_test_shape_flips(db_session):
    from app.services.feedback import record_quality_feedback
    from app.services.router import ModelRouter
    org, user, ex = _seed_org_user_exec(db_session, "final-prodshape-ok")
    for _ in range(6):
        record_quality_feedback(db_session, execution_id=ex.id, model_id=201,
                                domain="software", outcome_kind="acceptance",
                                success=False, accepted=False)
        record_quality_feedback(db_session, execution_id=ex.id, model_id=202,
                                domain="software", outcome_kind="acceptance",
                                success=True, accepted=True)
    cands = [_fb_cand(201, "benchking", 0.90), _fb_cand(202, "steady", 0.80)]
    learned = ModelRouter.route(_fb_analysis(), [], "BALANCED", None, cands,
                                strategy="BALANCED", db_session=db_session,
                                organization_id=org.id, user_id=user.id)
    assert learned.selected_model_id == "steady"  # id=int shape: feedback joins


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_prod_shape_feedback_route_misses_history(db_session):
    from app.services.feedback import record_quality_feedback
    from app.services.router import ModelRouter
    org, user, ex = _seed_org_user_exec(db_session, "final-prodshape-bad")
    for _ in range(6):
        record_quality_feedback(db_session, execution_id=ex.id, model_id=201,
                                domain="software", outcome_kind="acceptance",
                                success=False, accepted=False)
        record_quality_feedback(db_session, execution_id=ex.id, model_id=202,
                                domain="software", outcome_kind="acceptance",
                                success=True, accepted=True)
    cands = [_prod_shape_cand(201, "benchking", 0.90),
             _prod_shape_cand(202, "steady", 0.80)]
    learned = ModelRouter.route(_fb_analysis(), [], "BALANCED", None, cands,
                                strategy="BALANCED", db_session=db_session,
                                organization_id=org.id, user_id=user.id)
    assert learned.selected_model_id == "steady"
    assert learned.score_breakdown["benchking"]["quality_history_score"] is not None


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_profile_adapter_task_fit_provenance():
    prof = ModelProfile(
        model_id=1, name="multi", display_name="multi", provider_id=1,
        provider_name="p", status="active", enabled=True, healthy=True,
        capabilities={"coding"}, modalities={"text"}, context_window=128000,
        supports_tools=True, input_cost=5, output_cost=10,
        benchmark={"coding": 0.95, "math": 0.55}, extra={})
    ev_p = normalize_from_profile(prof, {}, None, task_domain="coding")
    cand = dict(model_id="multi", id="multi", name="multi", enabled=True,
                provider={"enabled": True, "healthy": True},
                capabilities=["coding"], context_window=128000,
                supports_tools=True, benchmarks={"coding": 0.95, "math": 0.55},
                latency_ms=500, success_rate=0.9,
                input_cost_per_million=5, output_cost_per_million=10)
    norm = _normalize_candidate(cand)
    norm["bench"] = 0.95  # what route() overwrites from _bench_for(category)
    ev_c = normalize_from_candidate(norm)
    assert ev_p.quality == pytest.approx(ev_c.quality)
    assert ev_p.task_fit == pytest.approx(ev_c.task_fit)


def test_manual_canonical_bypass_scope():
    snap = {"load_score": 0.0, "saturated": True, "rate_limited": False,
            "quota_remaining": 5, "circuit_state": None}
    prof = _profiles([_spec(1, "m", 0.5, 1, 2, 500)])[0]
    prof.extra = {"system_load": snap}
    ev = normalize_from_profile(prof, {}, snap, task_domain="coding")
    # Saturated load bypassed for MANUAL:
    ok, _ = manual_eligibility(ev, {"required_capabilities": ("coding",)})
    assert ok is True
    # Capability still blocks:
    ev2 = normalize_from_profile(prof, {}, snap, task_domain="coding")
    ev2.capabilities = set()
    ok2, reasons2 = manual_eligibility(ev2, {"required_capabilities": ("coding",)})
    assert ok2 is False and reasons2
    # Deprecated still blocks (decide_manual surfaces reasons, never substitutes):
    prof3 = _profiles([_spec(1, "m", 0.9, 1, 2, 500)])[0]
    prof3.status = "deprecated"
    ev3 = normalize_from_profile(prof3, {}, None)
    with pytest.raises(ValueError):
        decide_manual([ev3], ev3.model_id)


def test_manual_router_bypasses_threshold_and_unknown_pricing():
    specs = [_spec(1, "top", 0.95, 1, 2, 100), _spec(2, "weak", 0.5, 1, 2, 100)]
    # Bench threshold bypass (weak .50 < 0.60 BALANCED profile):
    d = ModelRouter.route(_analysis(), None, "BALANCED", None,
                          _candidates(specs), strategy="MANUAL",
                          manual_model_id="weak")
    assert d.selected_model_id == "weak"
    # Unknown-pricing bypass under a tiny budget:
    cands = _candidates(specs)
    for c in cands:
        c.pop("input_cost_per_million", None); c.pop("output_cost_per_million", None)
    d2 = ModelRouter.route(_analysis(), None, "BALANCED", 0.001, cands,
                           strategy="MANUAL", manual_model_id="weak")
    assert d2.selected_model_id == "weak"
    # Capability block still applies:
    bad = _candidates(specs)
    for c in bad:
        if c["model_id"] == "weak":
            c["capabilities"] = []
    with pytest.raises(ManualModelRejected):
        ModelRouter.route(_analysis(), None, "BALANCED", None, bad,
                          strategy="MANUAL", manual_model_id="weak")


# XFAIL-ACCOUNTING (b) LEGITIMATE CONTEXTUAL DIFFERENCE, converted to invariant.
# MANUAL bypass scope is explicitly scoped in production code: manual_mode
# suspends only the unknown-pricing and saturated-load rejections and clears
# hard_budget for unknown pricing (canonical_routing.py:744-750; comment at
# canonical_routing.py:1152 "bypass load saturation, unknown pricing, quality
# floor"). A KNOWN price over the caller's explicit budget is still rejected
# (canonical_routing.py:761-765 has no manual guard) -- the user's pick does
# not authorise overspend against a budget they themselves supplied. The
# companion passing test (test_manual_router_bypasses_threshold_and_unknown_pricing)
# pins the bypassed side; this pins the non-bypassed side.
def test_manual_known_overbudget_bypass_scope():
    specs = [_spec(1, "weak", 0.5, 1, 2, 100)]
    with pytest.raises(ManualModelRejected):
        ModelRouter.route(_analysis(), None, "BALANCED", 0.001,
                          _candidates(specs), strategy="MANUAL",
                          manual_model_id="weak")
    # Contrast context: SAME pick, UNKNOWN pricing, same $0.001 budget ->
    # bypassed (selected). Known-vs-unknown pricing is the precise scope line.
    cands = _candidates(specs)
    for c in cands:
        c.pop("input_cost_per_million", None)
        c.pop("output_cost_per_million", None)
    d = ModelRouter.route(_analysis(), None, "BALANCED", 0.001, cands,
                          strategy="MANUAL", manual_model_id="weak")
    assert d.selected_model_id == "weak"


def test_eligibility_before_scoring_rejected_cannot_pollute():
    # Eligibility (approved set) is decided before scoring in route():
    # a capability-rejected cheapest model neither appears nor shifts the
    # cost/speed normalization of the eligible pair.
    specs = [_spec(1, "badcheap", 0.99, 0.1, 0.2, 10),
             _spec(2, "good1", 0.9, 5, 10, 500),
             _spec(3, "good2", 0.8, 1, 2, 100)]
    cands = _candidates(specs)
    cands[0]["capabilities"] = []
    full = ModelRouter.route(_analysis(), None, "BALANCED", None, cands,
                             strategy="BALANCED", observed_stats=_observed(specs))
    assert all(c.model_id != "badcheap" for c in full.candidates)
    assert any(r["model_id"] == "badcheap" for r in full.rejected)
    solo = ModelRouter.route(_analysis(), None, "BALANCED", None,
                             _candidates(specs[1:]), strategy="BALANCED",
                             observed_stats=_observed(specs[1:]))
    assert {c.model_id: c.score for c in full.candidates} == pytest.approx(
        {c.model_id: c.score for c in solo.candidates})
    assert full.selected_model_id == solo.selected_model_id


def test_threshold_rejected_does_not_pollute_scoring():
    specs = [_spec(1, "cheaplow", 0.5, 0.1, 0.2, 10),
             _spec(2, "good1", 0.9, 5, 10, 500),
             _spec(3, "good2", 0.8, 1, 2, 100)]
    full = ModelRouter.route(_analysis(), None, "BALANCED", None,
                             _candidates(specs), strategy="BALANCED",
                             observed_stats=_observed(specs))
    solo = ModelRouter.route(_analysis(), None, "BALANCED", None,
                             _candidates(specs[1:]), strategy="BALANCED",
                             observed_stats=_observed(specs[1:]))
    assert {c.model_id: c.score for c in full.candidates} == pytest.approx(
        {c.model_id: c.score for c in solo.candidates})


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_budget_unknown_pricing_rank_vs_route():
    specs = [_spec(1, "mystery", 0.9, None, None, 100),
             _spec(2, "priced", 0.8, 1, 2, 200)]
    ranked = rank(_profiles(specs), task_domain="coding", policy="BALANCED",
                  budget=0.01, history=_history(specs))
    decision = ModelRouter.route(_analysis(), None, "BALANCED", 0.01,
                                 _candidates(specs), strategy="BALANCED",
                                 observed_stats=_observed(specs))
    assert ranked[0].name == decision.selected_model_id


# XFAIL-ACCOUNTING (b) LEGITIMATE CONTEXTUAL DIFFERENCE, converted to invariant.
# Token-basis contexts (endpoint-realistic): profile-style eligibility
# (filter_eligible + rank's internal eligibility, reason_style="profile")
# estimates at the ASSUMED 2000in/800out basis (canonical_routing.py:732-734;
# rank() token args feed SCORING cost only, ranking.py:568-569, and cannot
# reach profile eligibility), while router-style eligibility estimates at the
# analysis's ACTUAL tokens (complexity 3 -> 768 output; canonical_routing.py:730).
# $10/$20-per-1M at budget $0.0355: profile est $0.0360 -> edge rejected/demoted;
# router est $0.03536 -> edge kept (selected peer wins on BALANCED score).
def test_budget_token_basis_endpoint_defaults():
    specs = [_spec(1, "edge", 0.9, 10, 20, 100),
             _spec(2, "peer", 0.8, 1, 2, 200)]
    # Profile-style context: filter_eligible at assumed 2000/800 rejects edge.
    eligible, rejected = filter_eligible(_profiles(specs), budget=0.0355)
    assert [p.name for p in eligible] == ["peer"]
    assert [(r.name, r.reasons) for r in rejected] == [
        ("edge", ["budget 0.0355 < estimated minimum 0.036"])]
    # rank() internal eligibility uses the same profile basis: under
    # MAX_QUALITY the higher-bench edge is demoted behind peer.
    ranked = rank(_profiles(specs), task_domain="coding", policy="MAX_QUALITY",
                  budget=0.0355, history=_history(specs))  # default tokens 2000/800
    assert [c.name for c in ranked] == ["peer", "edge"]
    # Router-style context: actual 2000/768 keeps edge (in candidates, not
    # rejected); the BALANCED score pick is still peer.
    decision = ModelRouter.route(_analysis(), None, "BALANCED", 0.0355,
                                 _candidates(specs), strategy="BALANCED",
                                 observed_stats=_observed(specs))
    assert [c.model_id for c in decision.candidates] == ["peer", "edge"]
    assert decision.rejected == []
    assert decision.selected_model_id == "peer"


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_ru13_capability_alias_profile_side():
    keep_e, _rej, reasons = _elig_pair(
        profile_over={"capabilities": {"code"}},
        cand_over={"capabilities": ["code"]},
        elig_kw=dict(required_capabilities=("coding",)))
    assert keep_e is True and not reasons


@pytest.mark.xfail(strict=True, reason="RU-11: profile healthy=False rejects in canonical eligibility; candidate representation has no model-health field (_normalize_candidate keeps only provider_healthy, canonical candidate 'healthy' fallback reads provider), so router keeps. Context diff = missing model-health input in candidate shape; genuine adapter loss for producers that set top-level healthy.")
def test_ru11_model_health_candidate_side():
    keep_e, _rej, reasons = _elig_pair(profile_over={"healthy": False})
    assert keep_e is False and reasons


# XFAIL-ACCOUNTING (b) LEGITIMATE CONTEXTUAL DIFFERENCE, converted (see
# test_routing_consistency_probe.test_ru15_over_budget_token_basis_contexts
# for the full invariant): profile-style assumed 2000/800 vs router-style
# actual analysis tokens, both branches explicit in canonical_routing.py:730-734.
def test_ru15_token_basis():
    keep_e, _rej, reasons = _elig_pair(
        profile_over={"input_cost": 10.0, "output_cost": 20.0},
        cand_over={"input_cost_per_million": 10.0, "output_cost_per_million": 20.0},
        elig_kw=dict(budget=0.05),
        router_ctx={"budget_limit": 0.05, "needed_tokens": 100000})
    assert keep_e is True  # assumed 2000/800: est $0.036 < $0.05
    assert reasons == ["cost $1.015360 exceeds budget $0.050000"]  # actual 100k need
    keep_e2, _rej2, reasons2 = _elig_pair(
        profile_over={"input_cost": 10.0, "output_cost": 20.0},
        cand_over={"input_cost_per_million": 10.0, "output_cost_per_million": 20.0},
        elig_kw=dict(budget=0.05),
        router_ctx={"budget_limit": 0.05, "needed_tokens": 2000,
                    "output_tokens": 800})
    assert keep_e2 is True and reasons2 == []  # aligned tokens: both keep


# XFAIL-ACCOUNTING (b) LEGITIMATE CONTEXTUAL DIFFERENCE, converted (see
# test_routing_consistency_probe.test_ru26_caller_contexts_streaming_vs_tier):
# streaming requirement exists only in the filter_eligible caller's context
# (router ctx supplies none; TaskAnalysis has no streaming field), tier only
# in the router caller's context (filter_eligible has no user_tier param).
def test_ru26_feature_asymmetry():
    keep_e, _rej, reasons = _elig_pair(
        profile_over={"supports_streaming": False},
        elig_kw=dict(need_streaming=True))
    assert keep_e is False and reasons == []
    from app.services.analyzer import EntitlementTier
    keep_e2, _rej2, reasons2 = _elig_pair(
        cand_over={"min_tier": "ULTRA"},
        router_ctx={"user_tier": EntitlementTier.BASIC})
    assert keep_e2 is True and reasons2 == ["requires tier ULTRA"]


def test_eligibility_unified_holds_for_fixed_rus():
    # RU-10 lifecycle, RU-12 undeclared, RU-14 unknown context, RU-17 saturated:
    # both adapters now reject through canonical_eligibility.
    from tests.test_routing_consistency_probe import _load_snap
    snap = _load_snap(0.0)
    cases = [
        (dict(profile_over={"status": "deprecated"}, cand_over={"status": "deprecated"}), False),
        (dict(profile_over={"capabilities": set()}, drop_cand_keys=("capabilities",),
              elig_kw=dict(required_capabilities=("coding",))), False),
        (dict(profile_over={"context_window": None}, cand_over={"context_window": 0},
              elig_kw=dict(min_context=8000), router_ctx={"needed_tokens": 8000}), False),
        (dict(profile_over={"extra": {"system_load": snap}},
              cand_over={"system_load": snap}), False),
    ]
    for kw, expect_keep in cases:
        keep_e, _rej, reasons = _elig_pair(**kw)
        assert keep_e is expect_keep and bool(reasons) == (not expect_keep)


def test_canonical_weights_consolidate_env_both_namespaces(monkeypatch):
    from app.services.canonical_routing import default_weights as canonical_weights
    monkeypatch.setenv("ROUTER_W_BENCH", "0.9")
    # Canonical scorer (both rank and route) maps BENCH -> quality (+task_fit):
    assert canonical_weights()["quality"] == pytest.approx(0.9)
    monkeypatch.delenv("ROUTER_W_BENCH")
    monkeypatch.setenv("ROUTER_W_OBSERVED", "0.7")
    assert canonical_weights()["reliability"] == pytest.approx(0.7)


def test_endpoint_rankings_deprecated_demoted_and_router_pick_labelled(monkeypatch, db_session):
    # Endpoint wiring (functional, reusing reverification helpers): rank()
    # now demotes the deprecated profile to the tail via canonical
    # eligibility, and the dry-run router (status now carried into its
    # candidates) rejects it too - exactly one row is labelled router pick
    # and it is not the deprecated model, for every policy.
    from tests.test_routing_reverification import _call_endpoint, _endpoint_profiles

    for policy in ("BALANCED", "MAX_QUALITY", "MAX_EFFICIENCY", "FASTEST"):
        out = _call_endpoint(monkeypatch, db_session, _endpoint_profiles(), policy)
        assert out, policy
        assert {r["name"] for r in out} == {"cheapweak", "strongexp", "deprecatedbest"}
        assert out[0]["name"] != "deprecatedbest", policy
        picks = [r for r in out if r["is_router_pick"]]
        assert len(picks) == 1 and picks[0]["name"] != "deprecatedbest", policy
        assert out[0]["router_pick_model_id"] is not None, policy


@pytest.mark.regression  # FIXED 2026-12-13 (canonical unification pass)
def test_ru20_receipt_still_unlabelled():
    mystery = dict(model_id="mystery", id="mystery", enabled=True,
                   provider={"enabled": True, "healthy": True},
                   capabilities=["coding"], context_window=128000,
                   supports_tools=True, bench_score=0.7, latency_ms=500.0,
                   input_price=None, output_price=None, system_load=None)
    decision = ModelRouter.route(_analysis(), None, "BALANCED", None,
                                 [mystery], strategy="MAX_EFFICIENCY")
    assert "assum" in str(decision.receipt).lower()
