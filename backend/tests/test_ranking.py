"""Ranking -- normalization, policy adjustments and deterministic ordering."""

from __future__ import annotations

import pytest

from app.services.model_profile import ModelProfile
from app.services.ranking import (
    DEFAULT_WEIGHTS,
    FACTORS,
    ScoredCandidate,
    availability_unit,
    confidence_value,
    cost_unit,
    default_weights,
    expected_cost,
    quality_unit,
    rank,
    reliability_unit,
    retry_factor,
    speed_unit,
    task_fit_unit,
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


def _quality_king():
    return _profile(1, "quality-king", benchmark={"code": 0.9}, input_cost=50.0, output_cost=150.0)


def _value_king():
    return _profile(2, "value-king", benchmark={"code": 0.6}, input_cost=0.1, output_cost=0.2)


def _cheap_low_quality():
    return _profile(
        3, "cheap-low-quality", benchmark={"code": 0.4}, input_cost=0.1, output_cost=0.2
    )


def _history():
    return {
        1: {"n": 30, "confidence": 1.0, "decayed_success": 0.6, "p95_latency_ms": 400},
        2: {"n": 30, "confidence": 1.0, "decayed_success": 0.9, "p95_latency_ms": 40000},
        3: {"n": 5, "confidence": 5 / 30, "decayed_success": 0.95, "p95_latency_ms": 1000},
    }


def test_default_weights_and_env_override(monkeypatch):
    for name in FACTORS:
        monkeypatch.delenv(f"ROUTER_W_{name.upper()}", raising=False)
    assert default_weights() == DEFAULT_WEIGHTS
    monkeypatch.setenv("ROUTER_W_QUALITY", "0.7")
    monkeypatch.setenv("ROUTER_W_COST", "not-a-number")
    weights = default_weights()
    assert weights["quality"] == 0.7
    assert weights["cost"] == DEFAULT_WEIGHTS["cost"]
    assert set(weights) == set(FACTORS)


def test_task_fit_prefers_domain_then_mean_then_none():
    profile = _profile(1, "m", benchmark={"code": 0.9, "general": 0.5})
    assert task_fit_unit(profile, "code") == pytest.approx(0.9)
    assert task_fit_unit(profile, "unknown-domain") == pytest.approx(0.7)
    assert task_fit_unit(_profile(2, "empty", benchmark={}), "code") is None
    assert quality_unit(_profile(3, "explicit", benchmark={"quality": 0.77, "code": 0.2})) == 0.77


def test_expected_cost_and_retry_factor():
    profile = _profile(1, "m", input_cost=10.0, output_cost=30.0)
    factor, notes = retry_factor({"decayed_success": 0.5})
    assert factor == pytest.approx(2.0) and notes == []
    cost, notes = expected_cost(
        profile, input_tokens=2000, output_tokens=800, retry=factor
    )
    assert cost == pytest.approx((0.02 + 0.024) * 2.0)
    assert notes == []

    # The 0.35 success floor bounds the factor below the defensive cap of 3.
    assert retry_factor({"decayed_success": 0.05})[0] == pytest.approx(1 / 0.35)
    fallback, notes = retry_factor({})
    assert fallback == 1.0 and any("assumed" in note for note in notes)
    unknown, notes = expected_cost(
        _profile(2, "no-price", input_cost=None),
        input_tokens=2000,
        output_tokens=800,
        retry=1.0,
    )
    assert unknown is None and notes


def test_cost_speed_reliability_availability_units():
    assert cost_unit(0.5, [0.5, 1.0], budget=1.0) == pytest.approx(0.5)
    assert cost_unit(2.0, [1.0], budget=1.0) == 0.0
    assert cost_unit(2.0, [1.0, 2.0], budget=None) == pytest.approx(0.5)
    assert cost_unit(None, [1.0], budget=1.0) is None
    assert speed_unit(400.0, [200.0, 400.0]) == pytest.approx(0.5)
    assert speed_unit(None, [200.0]) is None
    assert reliability_unit({"decayed_success": 0.75})[0] == pytest.approx(0.75)
    assert reliability_unit({"success_rate": 0.6})[1] == [
        "decayed success unavailable: used success_rate"
    ]
    assert availability_unit(_profile(1, "m")) == 1.0
    assert availability_unit(_profile(2, "bad", status="degraded", healthy=False)) == pytest.approx(0.2)
    assert confidence_value({"n": 60}) == 1.0
    assert confidence_value({"n": 3}) == pytest.approx(0.1)
    assert uncertainty_penalty(0.5, 0.0) == pytest.approx(-0.05 - 0.05)
    assert uncertainty_penalty(0.0, 1.0) == 0.0


def test_balanced_and_auto_are_identical_and_quality_king_wins():
    profiles = [_quality_king(), _value_king()]
    history = _history()
    balanced = rank(profiles, task_domain="code", policy="BALANCED", history=history)
    auto = rank(profiles, task_domain="code", policy="AUTO", history=history)
    assert [candidate.model_id for candidate in balanced] == [1, 2]
    assert [candidate.model_id for candidate in auto] == [1, 2]
    assert [candidate.score for candidate in balanced] == [candidate.score for candidate in auto]


def test_max_quality_prefers_the_high_quality_model():
    ranked = rank(
        [_quality_king(), _value_king()],
        task_domain="code",
        policy="MAX_QUALITY",
        history=_history(),
    )
    assert [candidate.model_id for candidate in ranked] == [1, 2]
    assert ranked[0].score > ranked[1].score
    assert ranked[0].components["weight_quality"] == pytest.approx(0.70)
    assert ranked[0].components["weight_task_fit"] == pytest.approx(0.40)


def test_max_efficiency_doubles_cost_and_applies_quality_threshold():
    profiles = [_quality_king(), _value_king(), _cheap_low_quality()]
    ranked = rank(profiles, task_domain="code", policy="MAX_EFFICIENCY", history=_history())
    assert [candidate.model_id for candidate in ranked] == [2, 1, 3]  # ineligible cheap-low now retained in tail
    assert ranked[0].components["weight_cost"] == pytest.approx(0.40)
    assert all(
        any("quality threshold 0.55 applied" in note for note in c.assumptions)
        for c in ranked
    )


def test_max_efficiency_keeps_best_when_all_below_threshold():
    profiles = [_cheap_low_quality(), _profile(4, "also-low", benchmark={"code": 0.3})]
    ranked = rank(profiles, task_domain="code", policy="MAX_EFFICIENCY", history=_history())
    assert len(ranked) == 1
    assert any("kept highest-scoring model" in note for note in ranked[0].assumptions)


def test_fastest_triples_speed_weight():
    ranked = rank(
        [_quality_king(), _value_king()],
        task_domain="code",
        policy="FASTEST",
        history=_history(),
    )
    assert [candidate.model_id for candidate in ranked] == [1, 2]
    assert ranked[0].components["weight_speed"] == pytest.approx(0.30)


def test_uncertainty_penalty_reduces_score_for_unmeasured_models():
    profile = _profile(1, "m", benchmark={}, input_cost=None, output_cost=None)
    without_history = rank([profile], task_domain="code", policy="BALANCED")[0]
    with_history = rank(
        [profile],
        task_domain="code",
        policy="BALANCED",
        history={1: {"n": 30, "confidence": 1.0, "decayed_success": 1.0}},
    )[0]
    assert without_history.components["missing_component_ratio"] == pytest.approx(5 / 6)
    assert without_history.components["uncertainty_penalty"] < 0
    assert with_history.score > without_history.score
    assert with_history.components["missing_component_ratio"] < without_history.components[
        "missing_component_ratio"
    ]


def test_deterministic_tie_break_by_model_id():
    first = [_profile(9, "nine"), _profile(2, "two")]
    second = [_profile(2, "two"), _profile(9, "nine")]
    assert [c.model_id for c in rank(first, task_domain="code", policy="BALANCED")] == [2, 9]
    assert [c.model_id for c in rank(second, task_domain="code", policy="BALANCED")] == [2, 9]


def test_components_include_every_factor_weights_and_penalties():
    candidate = rank(
        [_quality_king()], task_domain="code", policy="BALANCED", history=_history()
    )[0]
    assert isinstance(candidate, ScoredCandidate)
    assert all(name in candidate.components for name in FACTORS)
    assert candidate.components["weights"] == DEFAULT_WEIGHTS
    for name in FACTORS:
        assert candidate.components[f"weight_{name}"] == DEFAULT_WEIGHTS[name]
    assert "missing_component_ratio" in candidate.components
    assert "uncertainty_penalty" in candidate.components
    assert "penalty" in candidate.components
    assert candidate.expected_cost is not None
    assert candidate.expected_latency_ms == 400
    assert candidate.confidence == 1.0


def test_domain_nested_history_and_explicit_weights(monkeypatch):
    for name in FACTORS:
        monkeypatch.delenv(f"ROUTER_W_{name.upper()}", raising=False)
    profiles = [_quality_king(), _value_king()]
    nested = {"code": _history()}
    ranked = rank(
        profiles,
        task_domain="code",
        policy="BALANCED",
        history=nested,
        weights={"quality": 0.1},
    )
    assert [candidate.model_id for candidate in ranked] == [2, 1]
    assert ranked[0].components["weights"]["quality"] == 0.1
