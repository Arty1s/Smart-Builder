"""Independent verification probes for Phase 2 routing/statistics claims.

Audit-only tests. They do not modify production code. Each test reconstructs
the documented behaviour from the public API and asserts measured values.
"""

from __future__ import annotations

import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.services.budget_guard import (
    UNKNOWN_PRICING_HARD_BUDGET,
    budget_ledgers,
    budget_reservations,
    reconcile,
    reserve,
    set_budget,
)
from app.services.eligibility import filter_eligible
from app.services.estimation import estimate_mode
from app.services.feedback import (
    DRIFT_DELTA,
    DRIFT_MIN_N,
    drift_flag,
    model_outcomes,
    model_stats,
    parse_domain,
    record_outcome,
    wilson_interval,
)
from app.services.model_profile import ModelProfile
from app.services.ranking import (
    FACTORS,
    calibrated_uncertainty_penalty,
    rank,
)
from app.services.semantic_classifier import (
    should_escalate,
    confidence_for,
)
from app.services.strategy import SINGLE_ADVANTAGE_EPSILON, select_strategy
from app.services.task_profile import TaskProfile, TaskDomain

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = BACKEND_ROOT / "scripts" / "classification_eval.json"


def _profile(model_id, name, q=0.8, in_cost=1.0, out_cost=2.0, lat=100, benchmark=None):
    if benchmark is None:
        benchmark = {"code": q}
    return ModelProfile(
        model_id=model_id,
        name=name,
        display_name=name,
        provider_id=1,
        provider_name="provider-a",
        status="active",
        enabled=True,
        healthy=True,
        capabilities=set(),
        modalities=set(),
        context_window=128000,
        max_output=4096,
        supports_tools=True,
        supports_streaming=True,
        supports_structured=True,
        input_cost=in_cost,
        output_cost=out_cost,
        cached_cost=None,
        pricing_verified_at=None,
        benchmark=benchmark,
        benchmark_samples={"code": 50},
        extra={},
    )


HISTORY = {
    1: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 500},
    2: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 100},
    3: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 250},
}


def _three_profiles():
    return [
        _profile(1, "m1", q=0.9, in_cost=10.0, out_cost=30.0, lat=500),
        _profile(2, "m2", q=0.6, in_cost=1.0, out_cost=4.0, lat=100),
        _profile(3, "m3", q=0.75, in_cost=5.0, out_cost=15.0, lat=250),
    ]


# ---------------------------------------------------------------------------
# 1. RANKING MATH
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("policy,expected_order", [
    ("BALANCED", [2, 1, 3]),
    ("AUTO", [2, 1, 3]),
    # RU-03 fix: MAX_QUALITY is lexicographic by quality component
    # (m1 .9 > m3 .75 > m2 .6), mirroring dispatch router semantics; the
    # previous [1,2,3] encoded weighted-blend compensation by cost/speed.
    ("MAX_QUALITY", [1, 3, 2]),
    ("MAX_EFFICIENCY", [2, 3, 1]),  # canonical: cheapest among quality>=0.55
    ("FASTEST", [2, 3, 1]),
    ("MANUAL", [2, 1, 3]),
])
def test_ranking_policy_order(policy, expected_order):
    profiles = _three_profiles()
    scored = rank(profiles, task_domain="code", policy=policy, history=HISTORY)
    assert [c.model_id for c in scored] == expected_order


def test_ranking_normalized_weights_sum_to_one():
    profiles = _three_profiles()
    for policy in ("BALANCED", "AUTO", "MAX_QUALITY", "MAX_EFFICIENCY", "FASTEST", "MANUAL"):
        scored = rank(profiles, task_domain="code", policy=policy, history=HISTORY)
        for cand in scored:
            weights = cand.components["normalized_weights"]
            assert sum(weights.values()) == pytest.approx(1.0, abs=1e-9)
            for name in FACTORS:
                assert cand.components[f"normalized_weight_{name}"] == pytest.approx(weights[name])


def test_ranking_dedupe_adjusted_fires_when_task_fit_equals_quality():
    # benchmark only has "code" -> quality_unit == task_fit_unit (both 0.8)
    profiles = [_profile(1, "same", q=0.8, benchmark={"code": 0.8})]
    scored = rank(profiles, task_domain="code", policy="BALANCED", history=HISTORY)[0]
    assert scored.components["quality"] == pytest.approx(0.8)
    assert scored.components["task_fit"] == pytest.approx(0.8)
    assert scored.components["dedupe_adjusted"] is True


def test_ranking_uncertainty_decay_values():
    # missing_ratio=1, confidence=0 -> capped raw -0.12, decayed by 1/(1+n/10)
    assert calibrated_uncertainty_penalty(1.0, 0.0, n_samples=0) == pytest.approx(-0.12)
    assert calibrated_uncertainty_penalty(1.0, 0.0, n_samples=10) == pytest.approx(-0.06)
    assert calibrated_uncertainty_penalty(1.0, 0.0, n_samples=90) == pytest.approx(-0.012)
    # verify decay factor explicitly
    for n, expected_decay in ((0, 1.0), (10, 0.5), (90, 0.1)):
        assert 1.0 / (1.0 + n / 10.0) == pytest.approx(expected_decay)


def test_ranking_tiebreak_stable_under_shuffled_input():
    # two identical-scoring models differing only by id
    p_a = _profile(1, "a", q=0.7, in_cost=2.0, out_cost=4.0, lat=200)
    p_b = _profile(2, "b", q=0.7, in_cost=2.0, out_cost=4.0, lat=200)
    hist = {
        1: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 200},
        2: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 200},
    }
    order1 = [c.model_id for c in rank([p_a, p_b], task_domain="code", policy="BALANCED", history=hist)]
    order2 = [c.model_id for c in rank([p_b, p_a], task_domain="code", policy="BALANCED", history=hist)]
    assert order1 == order2 == [1, 2]


def test_ranking_deterministic_repeated_calls():
    profiles = _three_profiles()
    results = []
    for _ in range(5):
        scored = rank(profiles, task_domain="code", policy="BALANCED", history=HISTORY)
        serialized = [
            {
                "model_id": c.model_id,
                "score": c.score,
                "components": c.components,
                "expected_cost": c.expected_cost,
                "expected_latency_ms": c.expected_latency_ms,
                "confidence": c.confidence,
            }
            for c in scored
        ]
        results.append(serialized)
    for r in results[1:]:
        assert r == results[0]


# ---------------------------------------------------------------------------
# 2. FEEDBACK STATS
# ---------------------------------------------------------------------------


def test_wilson_known_values():
    iv = wilson_interval(5, 10)
    assert iv[0] == pytest.approx(0.236593, abs=1e-6)
    assert iv[1] == pytest.approx(0.763407, abs=1e-6)
    # task's rounded claim
    assert iv[0] == pytest.approx(0.237, abs=0.001)
    assert iv[1] == pytest.approx(0.763, abs=0.001)
    iv2 = wilson_interval(50, 100)
    assert iv2[0] == pytest.approx(0.403832, abs=1e-6)
    assert iv2[1] == pytest.approx(0.596168, abs=1e-6)


def test_half_life_decay_on_dated_rows(db_session):
    now = datetime.now(timezone.utc)
    # clean any rows
    db_session.execute(model_outcomes.delete() if hasattr(model_outcomes, "delete") else model_outcomes.delete())
    # direct insert with explicit created_at
    from sqlalchemy import insert as _insert

    db_session.execute(
        _insert(model_outcomes).values(
            model_id=1, execution_id=1, domain="coding", success=True,
            cost=0.01, latency_ms=100, retries=0, provider_error=False,
            created_at=now,
        )
    )
    db_session.execute(
        _insert(model_outcomes).values(
            model_id=1, execution_id=1, domain="coding", success=False,
            cost=0.01, latency_ms=100, retries=0, provider_error=False,
            created_at=now - timedelta(days=30),
        )
    )
    db_session.commit()
    stats = model_stats(db_session, 1, domain="coding")
    # weights 1 and 0.5 -> success 1 / 1.5 = 0.6667
    assert stats["decayed_success"] == pytest.approx(2.0 / 3.0, abs=1e-6)


def test_provider_error_separation(db_session):
    record_outcome(db_session, execution_id=1, model_id=1, domain="coding",
                   success=False, cost=0.01, latency_ms=100, provider_error=True)
    record_outcome(db_session, execution_id=2, model_id=1, domain="coding",
                   success=True, cost=0.01, latency_ms=100, provider_error=False)
    stats = model_stats(db_session, 1, domain="coding")
    assert stats["n"] == 2
    assert stats["provider_error_n"] == 1
    assert stats["quality_n"] == 1
    assert stats["successes"] == 1
    assert stats["success_rate"] == 1.0
    assert stats["availability"] == pytest.approx(0.5)


def test_complexity_strata_parse_coding_complex(db_session):
    assert parse_domain("coding@complex") == ("coding", "complex")
    record_outcome(db_session, execution_id=1, model_id=1, domain="coding",
                   success=True, cost=0.01, latency_ms=100, complexity="complex")
    assert model_stats(db_session, 1, domain="coding", complexity="complex")["n"] == 1
    assert model_stats(db_session, 1, domain="coding", complexity="simple")["n"] == 0


def test_drift_flag_boundaries(db_session):
    # n >= 10 each window required; delta must be > 0.15 (strict)
    # trigger: prior 10 all failure, recent 20 all success -> recent window has
    # 20 (>=min_n), prior window has 10 (>=min_n), delta 1.0 > 0.15
    for _ in range(10):
        record_outcome(db_session, execution_id=1, model_id=1, domain="coding", success=False, cost=0.01, latency_ms=100)
    for _ in range(20):
        record_outcome(db_session, execution_id=1, model_id=1, domain="coding", success=True, cost=0.01, latency_ms=100)
    assert drift_flag(db_session, 1) is True

    # below min_n: prior 9, recent 20 -> prior window below min_n -> False
    for _ in range(9):
        record_outcome(db_session, execution_id=2, model_id=2, domain="coding", success=False, cost=0.01, latency_ms=100)
    for _ in range(20):
        record_outcome(db_session, execution_id=2, model_id=2, domain="coding", success=True, cost=0.01, latency_ms=100)
    assert drift_flag(db_session, 2) is False

    # delta ~0.10 must NOT trigger (below 0.15 threshold)
    # prior 20: 15 success + 5 failure = 0.75; recent 20: 17 success + 3 failure = 0.85
    for _ in range(15):
        record_outcome(db_session, execution_id=3, model_id=3, domain="coding", success=True, cost=0.01, latency_ms=100)
    for _ in range(5):
        record_outcome(db_session, execution_id=3, model_id=3, domain="coding", success=False, cost=0.01, latency_ms=100)
    for _ in range(17):
        record_outcome(db_session, execution_id=3, model_id=3, domain="coding", success=True, cost=0.01, latency_ms=100)
    for _ in range(3):
        record_outcome(db_session, execution_id=3, model_id=3, domain="coding", success=False, cost=0.01, latency_ms=100)
    assert drift_flag(db_session, 3) is False


@pytest.mark.regression
def test_drift_flag_exact_point_one_five_boundary(db_session):
    # prior 20: 14 success + 6 failure = 0.70; recent 20: 17 success + 3 failure = 0.85
    for _ in range(14):
        record_outcome(db_session, execution_id=4, model_id=4, domain="coding", success=True, cost=0.01, latency_ms=100)
    for _ in range(6):
        record_outcome(db_session, execution_id=4, model_id=4, domain="coding", success=False, cost=0.01, latency_ms=100)
    for _ in range(17):
        record_outcome(db_session, execution_id=4, model_id=4, domain="coding", success=True, cost=0.01, latency_ms=100)
    for _ in range(3):
        record_outcome(db_session, execution_id=4, model_id=4, domain="coding", success=False, cost=0.01, latency_ms=100)
    # nominally delta == 0.15, expected NOT to trigger under a strict > 0.15 rule
    assert drift_flag(db_session, 4) is False


def test_cost_per_success_none_at_zero_successes(db_session):
    record_outcome(db_session, execution_id=1, model_id=1, domain="coding",
                   success=False, cost=0.01, latency_ms=100)
    stats = model_stats(db_session, 1, domain="coding")
    assert stats["successes"] == 0
    assert stats["cost_per_success"] is None


# ---------------------------------------------------------------------------
# 3. STRATEGY ESTIMATION
# ---------------------------------------------------------------------------


def test_critical_path_parallel_uses_max():
    tasks = [
        {"id": "a", "agent_role": "worker", "latency_ms": 10_000},
        {"id": "b", "agent_role": "worker", "latency_ms": 10_000},
    ]
    est = estimate_mode("SAME_MODEL_MULTI", profile={"needs_validation": True}, candidates=[], plan_tasks=tasks)
    # candidates empty -> pricing None; but critical path still works
    assert est.critical_path_s == pytest.approx(10.0)


def test_unknown_pricing_propagates_none():
    est = estimate_mode("SINGLE", profile={}, candidates=[{"model_id": "mystery", "quality": 0.6}])
    assert est.expected_cost is None


def test_multi_cheaper_than_same_model_secondary_cheap():
    candidates = [
        {"model_id": "primary", "quality": 0.80, "bench_score": 0.80, "input_price": 2.0, "output_price": 8.0, "input_tokens": 1000, "output_tokens": 500},
        {"model_id": "secondary", "quality": 0.70, "bench_score": 0.70, "input_price": 1.0, "output_price": 4.0, "input_tokens": 1000, "output_tokens": 500},
    ]
    profile = {"needs_validation": True, "primary_domain": "software", "secondary_domains": ["data"], "complexity": 4}
    same = estimate_mode("SAME_MODEL_MULTI", profile=profile, candidates=candidates)
    multi = estimate_mode("MULTI_MODEL_MULTI", profile=profile, candidates=candidates)
    assert multi.expected_cost == pytest.approx(0.027882, abs=1e-5)
    assert same.expected_cost == pytest.approx(0.031412, abs=1e-5)
    assert multi.expected_cost < same.expected_cost


def test_budget_tight_forces_single():
    from app.services.task_profile import TaskProfile
    tp = TaskProfile(intent="t", primary_domain=TaskDomain.SOFTWARE, complexity=4, deliverable="d", needs_validation=True)
    candidates = [
        {"model_id": "primary", "quality": 0.80, "bench_score": 0.80, "input_price": 2.0, "output_price": 8.0, "input_tokens": 1000, "output_tokens": 500},
        {"model_id": "secondary", "quality": 0.70, "bench_score": 0.70, "input_price": 1.0, "output_price": 4.0, "input_tokens": 1000, "output_tokens": 500},
    ]
    choice = select_strategy(tp, candidates, "BALANCED", budget=0.014)
    assert choice.mode == "SINGLE"
    assert "budget" in choice.rationale.lower()


# ---------------------------------------------------------------------------
# 4. DETERMINISM (already covered above; extra shuffled-order check for rank)
# ---------------------------------------------------------------------------


def test_ranking_shuffled_input_same_output():
    profiles = _three_profiles()
    rng = random.Random(42)
    shuffled = list(profiles)
    rng.shuffle(shuffled)
    a = rank(profiles, task_domain="code", policy="BALANCED", history=HISTORY)
    b = rank(shuffled, task_domain="code", policy="BALANCED", history=HISTORY)
    assert [c.model_id for c in a] == [c.model_id for c in b]
    assert [c.score for c in a] == [c.score for c in b]


# ---------------------------------------------------------------------------
# 5. CLASSIFICATION
# ---------------------------------------------------------------------------


def test_classification_accuracy_recomputed_manually():
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    from app.services.analyzer import TaskAnalyzer
    from app.services.semantic_classifier import confidence_for

    cases = dataset["cases"]
    correct = 0
    checked = 0
    field_hits = {"domain": 0, "min_complexity": 0, "requires_validation": 0, "multilingual": 0, "ambiguity": 0}
    field_totals = {k: 0 for k in field_hits}
    confusion: dict[str, dict[str, int]] = {}
    for case in cases:
        prompt = case["prompt"]
        context = case.get("context")
        profile = TaskAnalyzer().analyze_profile(prompt, context)
        domain = profile.primary_domain.value if hasattr(profile.primary_domain, "value") else str(profile.primary_domain)
        info = confidence_for(prompt, profile)
        expected = case.get("expected", {})
        if "primary_domain" in expected:
            checked += 1
            field_totals["domain"] += 1
            if domain == expected["primary_domain"]:
                correct += 1
                field_hits["domain"] += 1
        if "min_complexity" in expected:
            field_totals["min_complexity"] += 1
            if profile.complexity >= int(expected["min_complexity"]):
                field_hits["min_complexity"] += 1
        if "requires_validation" in expected:
            field_totals["requires_validation"] += 1
            if profile.needs_validation == bool(expected["requires_validation"]):
                field_hits["requires_validation"] += 1
        if "multilingual" in expected:
            field_totals["multilingual"] += 1
            if info["multilingual"] == bool(expected["multilingual"]):
                field_hits["multilingual"] += 1
        if "ambiguity_expected" in expected:
            field_totals["ambiguity"] += 1
            if info["ambiguous"] == bool(expected["ambiguity_expected"]):
                field_hits["ambiguity"] += 1
        exp_domain = expected.get("primary_domain", "?")
        confusion.setdefault(exp_domain, {}).setdefault(domain, 0)
        confusion[exp_domain][domain] += 1

    accuracy = correct / checked
    assert accuracy == pytest.approx(1.0)
    assert checked == 40
    # field agreement for ambiguity is the reported 0.725
    ambiguity_agreement = field_hits["ambiguity"] / field_totals["ambiguity"]
    assert ambiguity_agreement == pytest.approx(0.725)


def test_classification_ambiguity_confusion_counts():
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    from app.services.analyzer import TaskAnalyzer
    from app.services.semantic_classifier import confidence_for

    tp = fp = tn = fn = 0
    for case in dataset["cases"]:
        expected_ambig = case.get("expected", {}).get("ambiguity_expected")
        if expected_ambig is None:
            continue
        profile = TaskAnalyzer().analyze_profile(case["prompt"], case.get("context"))
        info = confidence_for(case["prompt"], profile)
        pred = bool(info["ambiguous"])
        exp = bool(expected_ambig)
        if exp and pred:
            tp += 1
        elif (not exp) and pred:
            fp += 1
        elif (not exp) and (not pred):
            tn += 1
        else:
            fn += 1
    # reported over-flagging: 11 false positives, 0 false negatives
    assert fp == 11
    assert fn == 0
    assert tp == 6
    assert tn == 23


def test_classification_escalate_boundaries():
    # complexity 4 escalates even for a single-domain profile
    p4 = TaskProfile(intent="x", primary_domain=TaskDomain.GENERAL, complexity=4, deliverable="y")
    dec4 = should_escalate("simple prompt here", p4)
    assert dec4["escalate"] is True
    assert dec4["triggers"]["high_complexity"] is True

    # complexity 2 + single domain does not escalate even with ambiguity
    p2 = TaskProfile(intent="x", primary_domain=TaskDomain.GENERAL, complexity=2, deliverable="y")
    dec2 = should_escalate("Fix it somehow.", p2)
    assert dec2["escalate"] is False
    assert dec2["cheap_fast_path"] is True


# ---------------------------------------------------------------------------
# 6. BUDGET
# ---------------------------------------------------------------------------


def test_budget_reserve_reconcile_sequential(db_session):
    set_budget(db_session, scope="org", scope_id=1, limit_usd=1.0)
    r1 = reserve(db_session, org_id=1, user_id=None, amount_usd=0.25, execution_id=1)
    r2 = reserve(db_session, org_id=1, user_id=None, amount_usd=0.25, execution_id=2)
    r3 = reserve(db_session, org_id=1, user_id=None, amount_usd=0.25, execution_id=3)
    r4 = reserve(db_session, org_id=1, user_id=None, amount_usd=0.25, execution_id=4)
    assert r1.id != r2.id
    bal = db_session.execute(select(budget_ledgers)).first()
    assert round(bal.reserved_usd, 6) == pytest.approx(1.0)
    # fifth should fail
    with pytest.raises(Exception):
        reserve(db_session, org_id=1, user_id=None, amount_usd=0.25, execution_id=5)
    # reconcile first: clamp actual to reserved, release remainder
    res = reconcile(db_session, r1.id, 0.10)
    assert res["adjustment_written"] is True
    assert res["released_usd"] == pytest.approx(0.15)
    # idempotent second reconcile
    res2 = reconcile(db_session, r1.id, 0.10)
    assert res2["adjustment_written"] is False
    # remaining reflects release
    bal2 = db_session.execute(select(budget_ledgers)).first()
    assert round(bal2.reserved_usd, 6) == pytest.approx(0.75)


def test_budget_hard_budget_excludes_unknown_pricing_integration():
    unknown = _profile(99, "unknown", in_cost=None, out_cost=None)
    known = _profile(1, "known", in_cost=1.0, out_cost=2.0)
    eligible, rejected = filter_eligible(
        [unknown, known], budget=10.0, hard_budget=True
    )
    assert [p.model_id for p in eligible] == [1]
    assert any(UNKNOWN_PRICING_HARD_BUDGET in r.reasons for r in rejected)


# ---------------------------------------------------------------------------
# 7. (Regression is run separately; no in-test regression.)
# ---------------------------------------------------------------------------


def test_epsilon_constant_documented():
    assert SINGLE_ADVANTAGE_EPSILON == pytest.approx(0.02)
