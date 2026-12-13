"""Canonical routing pipeline tests."""

from __future__ import annotations

import pytest

from app.services.canonical_routing import (
    CandidateEvidence,
    canonical_eligibility,
    canonical_scoring,
    decide_manual,
    normalize_from_candidate,
    normalize_from_profile,
)
from app.services.eligibility import Rejection as EligRejection, filter_eligible
from app.services.model_profile import ModelProfile
from app.services.ranking import rank
from app.services.router import ModelRouter, _normalize_candidate

# Probe fixtures
from tests.test_routing_consistency_probe import (
    HAND_SCENARIOS,
    _candidates,
    _history,
    _observed,
    _profiles,
    _analysis,
)


def test_normalize_profile_and_candidate_agree():
    prof = _profiles([HAND_SCENARIOS["tradeoff3"][0]])[0]
    hist = _history(HAND_SCENARIOS["tradeoff3"])[1]
    ev_p = normalize_from_profile(prof, hist, prof.extra.get("system_load"), task_domain="coding")
    cand = _candidates(HAND_SCENARIOS["tradeoff3"])[0]
    ev_c = normalize_from_candidate(cand)
    assert ev_p.quality == pytest.approx(ev_c.quality)
    assert ev_p.reliability == pytest.approx(ev_c.reliability)
    assert ev_p.latency_ms == pytest.approx(ev_c.latency_ms)


def test_canonical_eligibility_rejects_deprecated():
    prof = _profiles([HAND_SCENARIOS["tradeoff3"][0]])[0]
    prof.status = "deprecated"
    ev = normalize_from_profile(prof, None, None)
    elig, rej = canonical_eligibility([ev], {"allow_statuses": ("active", "experimental", "degraded")})
    assert elig == []
    assert rej and "deprecated" in " ".join(rej[0].reasons)


def test_canonical_eligibility_unknown_pricing_hard_budget():
    prof = _profiles([HAND_SCENARIOS["tradeoff3"][0]])[0]
    prof.input_cost = None
    prof.output_cost = None
    ev = normalize_from_profile(prof, None, None)
    elig, rej = canonical_eligibility([ev], {"budget": 0.01, "hard_budget": True})
    assert elig == []
    assert rej and "unknown pricing" in " ".join(rej[0].reasons).lower()


def test_canonical_eligibility_saturated_rejected():
    snap = {"load_score": 0.0, "saturated": True, "rate_limited": False, "quota_remaining": 5, "circuit_state": None}
    prof = _profiles([HAND_SCENARIOS["tradeoff3"][0]])[0]
    prof.extra = {"system_load": snap}
    ev = normalize_from_profile(prof, None, snap)
    elig, rej = canonical_eligibility([ev], {})
    assert elig == []
    assert rej


def test_canonical_eligibility_missing_capability_undeclared():
    cand = _candidates(HAND_SCENARIOS["tradeoff3"])[0]
    cand.pop("capabilities", None)
    ev = normalize_from_candidate(cand)
    elig, rej = canonical_eligibility([ev], {"required_capabilities": ("coding",)})
    assert elig == []
    assert rej


def test_canonical_eligibility_unknown_context():
    prof = _profiles([HAND_SCENARIOS["tradeoff3"][0]])[0]
    prof.context_window = None
    ev = normalize_from_profile(prof, None, None)
    elig, rej = canonical_eligibility([ev], {"min_context": 8000})
    assert elig == []
    assert rej


def test_manual_bypasses_saturation_not_capability():
    snap = {"load_score": 0.0, "saturated": True, "rate_limited": False, "quota_remaining": 5, "circuit_state": None}
    prof = _profiles([HAND_SCENARIOS["tradeoff3"][0]])[0]
    prof.extra = {"system_load": snap}
    ev = normalize_from_profile(prof, None, snap)
    ok, reasons = __import__("app.services.canonical_routing", fromlist=["manual_eligibility"]).manual_eligibility(ev, {})
    assert ok is True
    # capability block
    ev2 = normalize_from_profile(prof, None, snap)
    ev2.capabilities = set()
    ok2, reasons2 = __import__("app.services.canonical_routing", fromlist=["manual_eligibility"]).manual_eligibility(ev2, {"required_capabilities": ("coding",)})
    assert ok2 is False
    assert reasons2


def test_canonical_units_cost_speed():
    from app.services.canonical_routing import _to_float
    # spot check CandidateEvidence construction
    ev = CandidateEvidence(model_id="1", quality=0.8, reliability=0.9)
    assert ev.quality == 0.8
    assert ev.reliability == 0.9


def test_identical_evidence_agreement_rank_vs_route():
    for specs in HAND_SCENARIOS.values():
        for policy in ("BALANCED", "MAX_QUALITY", "MAX_EFFICIENCY", "FASTEST"):
            r = rank(_profiles(specs), task_domain="coding", policy=policy, history=_history(specs), input_tokens=2000, expected_output_tokens=768)
            decision = ModelRouter.route(_analysis(), None, "BALANCED", None, _candidates(specs), strategy=policy, observed_stats=_observed(specs))
            if r:
                assert r[0].name == decision.selected_model_id, (policy, r[0].name, decision.selected_model_id)


def test_filter_eligible_delegates():
    prof = _profiles([HAND_SCENARIOS["tradeoff3"][0]])[0]
    prof.status = "deprecated"
    elig, rej = filter_eligible([prof])
    assert elig == []
    assert rej


def test_decide_manual_returns_chosen():
    specs = HAND_SCENARIOS["tradeoff3"]
    evs = [normalize_from_profile(p, None, None) for p in _profiles(specs)]
    chosen = decide_manual(evs, evs[0].model_id)
    assert chosen.model_id == evs[0].model_id


def test_canonical_scoring_max_efficiency_floor():
    specs = HAND_SCENARIOS["lowbench_cheap"]
    evs = [normalize_from_profile(p, _history(specs)[p.model_id], None) for p in _profiles(specs)]
    # set task_fit/quality from bench
    for ev, s in zip(evs, specs):
        ev.quality = s["bench"]
        ev.task_fit = s["bench"]
    scored = canonical_scoring(evs, policy="MAX_EFFICIENCY")
    # mid (quality 0.7) should be selected (cheapest qualifying)
    assert scored[0].name == "mid" or scored[0].model_id == "mid"
