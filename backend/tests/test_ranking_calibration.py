"""Ranking calibration -- normalization, dedupe, decay, policies, labels."""

from __future__ import annotations

import pytest

from app.services.model_profile import ModelProfile
from app.services.ranking import (
    DEFAULT_WEIGHTS,
    FACTORS,
    calibrated_uncertainty_penalty,
    efficiency_quality_threshold,
    normalize_weights,
    rank,
    uncertainty_penalty,
)


def _profile(model_id, name, **overrides):
    values = dict(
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
        input_cost=1.0,
        output_cost=2.0,
        cached_cost=None,
        pricing_verified_at=None,
        benchmark={"code": 0.8},
        benchmark_samples={"code": 50},
        extra={},
    )
    values.update(overrides)
    return ModelProfile(**values)


def _history():
    return {
        1: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 100},
        2: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 1000},
    }


def test_normalized_weights_sum_to_one_for_every_policy():
    profiles = [_profile(1, "a"), _profile(2, "b", benchmark={"code": 0.3})]
    cases = [
        ("BALANCED", {}),
        ("MAX_QUALITY", {}),
        ("MAX_EFFICIENCY", {}),
        ("FASTEST", {}),
        ("AUTO", {"task_profile": {"complexity": 5, "validation": "strict"}}),
    ]
    for policy, kwargs in cases:
        scored = rank(profiles, task_domain="code", policy=policy, history=_history(), **kwargs)
        for candidate in scored:
            weights = candidate.components["normalized_weights"]
            assert sum(weights.values()) == pytest.approx(1.0)
            for name in FACTORS:
                assert candidate.components[f"normalized_weight_{name}"] == pytest.approx(
                    weights[name]
                )


def test_normalize_weights_handles_zero_total():
    equal = normalize_weights({name: 0.0 for name in FACTORS})
    assert sum(equal.values()) == pytest.approx(1.0)
    assert set(equal) == set(FACTORS)


def test_dedupe_adjusted_halves_fit_weight_when_benchmarks_match():
    same_source = rank([_profile(1, "same")], task_domain="code", policy="BALANCED")[0]
    different_source = rank(
        [_profile(2, "different", benchmark={"code": 0.8, "quality": 0.4})],
        task_domain="code",
        policy="BALANCED",
    )[0]
    assert same_source.components["quality"] == pytest.approx(0.8)
    assert same_source.components["task_fit"] == pytest.approx(0.8)
    assert same_source.components["dedupe_adjusted"] is True
    # Raw 0.20 halved to 0.10, total 1.00 -> 0.90, so 0.10/0.90 = 0.1111.
    assert same_source.components["normalized_weight_task_fit"] == pytest.approx(0.10 / 0.90)
    assert "fit weight halved" in same_source.components["calibration_note"]

    # Canonical unification (FD task-fit provenance): the profile adapter now
    # takes domain-specific benchmark evidence as quality (matching the
    # candidate adapter), so quality == task_fit here too and dedupe fires.
    # The pre-canonical behavior (quality from the "quality" key, task_fit
    # from the domain key) was exactly the adapter divergence being removed.
    assert different_source.components["dedupe_adjusted"] is True
    assert different_source.components["normalized_weight_task_fit"] == pytest.approx(0.10 / 0.90)


def test_uncertainty_penalty_is_capped_at_0_12():
    raw = uncertainty_penalty(1.0, 0.0)
    assert raw == pytest.approx(-0.15)
    assert calibrated_uncertainty_penalty(1.0, 0.0, n_samples=0) == pytest.approx(-0.12)
    assert calibrated_uncertainty_penalty(0.5, 0.0, n_samples=0) == pytest.approx(-0.10)


def test_uncertainty_penalty_decays_with_n_and_does_not_exclude_new_models():
    zero = calibrated_uncertainty_penalty(1.0, 0.0, n_samples=0)
    ten = calibrated_uncertainty_penalty(1.0, 0.0, n_samples=10)
    thirty = calibrated_uncertainty_penalty(1.0, 0.0, n_samples=30)
    assert ten == pytest.approx(zero / 2.0)
    assert thirty == pytest.approx(zero / 4.0)

    profile = _profile(1, "new", benchmark={"code": 0.7})
    new = rank([profile], task_domain="code", policy="BALANCED", history={1: {"n": 0}})[0]
    seasoned = rank(
        [profile], task_domain="code", policy="BALANCED", history={1: {"n": 40, "confidence": 1.0}}
    )[0]
    assert new.score > 0.0  # not permanently excluded
    assert seasoned.score > new.score
    assert seasoned.components["uncertainty_penalty"] > new.components["uncertainty_penalty"]


def test_max_efficiency_threshold_comes_from_env_after_normalization(monkeypatch):
    monkeypatch.delenv("MAX_EFFICIENCY_QUALITY_THRESHOLD", raising=False)
    assert efficiency_quality_threshold() == pytest.approx(0.55)
    monkeypatch.setenv("MAX_EFFICIENCY_QUALITY_THRESHOLD", "0.70")
    assert efficiency_quality_threshold() == pytest.approx(0.70)

    profiles = [
        _profile(1, "mid", benchmark={"code": 0.60}),
        _profile(2, "high", benchmark={"code": 0.80}),
    ]
    ranked = rank(
        profiles,
        task_domain="code",
        policy="MAX_EFFICIENCY",
        history={
            1: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 200},
            2: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 200},
        },
    )
    assert [candidate.model_id for candidate in ranked] == [2]
    assert any("quality threshold 0.7 applied" in note for note in ranked[0].assumptions)
    assert sum(ranked[0].components["normalized_weights"].values()) == pytest.approx(1.0)


def test_fastest_prefers_expected_end_to_end_latency_then_falls_back():
    profiles = [_profile(1, "a"), _profile(2, "b")]
    full = {
        1: {
            "n": 30,
            "confidence": 1.0,
            "decayed_success": 0.9,
            "p95_latency_ms": 100,
            "expected_end_to_end_latency_s": 5.0,
        },
        2: {
            "n": 30,
            "confidence": 1.0,
            "decayed_success": 0.9,
            "p95_latency_ms": 1000,
            "expected_end_to_end_latency_s": 1.0,
        },
    }
    by_end_to_end = rank(profiles, task_domain="code", policy="FASTEST", history=full)
    assert [candidate.model_id for candidate in by_end_to_end] == [2, 1]
    assert by_end_to_end[0].expected_latency_ms == pytest.approx(1000.0)
    assert any("expected_end_to_end_latency_s" in note for note in by_end_to_end[0].assumptions)

    p95_only = {
        1: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 100},
        2: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 1000},
    }
    by_p95 = rank(profiles, task_domain="code", policy="FASTEST", history=p95_only)
    assert [candidate.model_id for candidate in by_p95] == [1, 2]


def test_auto_adapts_weights_from_complexity_and_validation():
    profiles = [_profile(1, "a"), _profile(2, "b", benchmark={"code": 0.3})]
    plain = rank(
        profiles, task_domain="code", policy="AUTO", history=_history()
    )[0]
    adapted = rank(
        profiles,
        task_domain="code",
        policy="AUTO",
        history=_history(),
        task_profile={"complexity": 5, "validation": "strict"},
    )[0]
    assert adapted.components["normalized_weight_quality"] > plain.components[
        "normalized_weight_quality"
    ]
    assert "AUTO: complex task" in adapted.components["calibration_note"]
    assert "AUTO: strict validation" in adapted.components["calibration_note"]
    assert sum(adapted.components["normalized_weights"].values()) == pytest.approx(1.0)

    explicit = rank(
        profiles,
        task_domain="code",
        policy="AUTO",
        history=_history(),
        complexity=1,
        validation="lenient",
    )[0]
    assert explicit.components["normalized_weight_cost"] > plain.components[
        "normalized_weight_cost"
    ]


def test_confidence_is_labeled_heuristic_never_a_probability():
    candidate = rank(
        [_profile(1, "a")], task_domain="code", policy="BALANCED", history=_history()
    )[0]
    assert candidate.components["confidence_kind"] == "heuristic"
    assert candidate.confidence_kind == "heuristic"
    note = candidate.components["calibration_note"].lower()
    assert "heuristic" in note
    assert "probability" not in note


def test_raw_policy_weights_remain_backward_compatible():
    profiles = [_profile(1, "a", input_cost=50.0, output_cost=150.0), _profile(2, "b")]
    balanced = rank(profiles, task_domain="code", policy="BALANCED", history=_history())[0]
    assert balanced.components["weights"] == DEFAULT_WEIGHTS
    for name in FACTORS:
        assert balanced.components[f"weight_{name}"] == DEFAULT_WEIGHTS[name]
    quality = rank(profiles, task_domain="code", policy="MAX_QUALITY", history=_history())[0]
    assert quality.components["weight_quality"] == pytest.approx(0.70)
    assert quality.components["weight_task_fit"] == pytest.approx(0.40)
    assert sum(quality.components["normalized_weights"].values()) == pytest.approx(1.0)
