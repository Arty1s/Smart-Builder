"""Router v3 — execution strategy selection (Team A)."""

from __future__ import annotations

import pytest

from app.services.strategy import StrategyChoice, select_strategy
from app.services.task_profile import TaskProfile


def candidates(**overrides):
    base = [
        {"model_id": "m1", "score": 0.80, "expected_cost": 0.05, "expected_latency_ms": 100.0},
        {"model_id": "m2", "score": 0.70, "expected_cost": 0.03, "expected_latency_ms": 80.0},
    ]
    for key, value in overrides.items():
        for candidate in base:
            candidate[key] = value
    return base


def profile(**overrides):
    data = {
        "intent": "test task",
        "primary_domain": "software",
        "complexity": 3,
        "deliverable": "done",
        "needs_validation": False,
        "risk_level": "low",
    }
    data.update(overrides)
    return TaskProfile(**data)


def test_simple_task_selects_single_under_auto():
    choice = select_strategy(
        profile(primary_domain="translation", complexity=1, needs_validation=False),
        candidates(),
        "AUTO",
        None,
    )
    assert choice.mode == "SINGLE"
    assert "SINGLE" in choice.rationale
    assert choice.expected_cost == pytest.approx(0.05)  # 1x of best-scoring candidate
    assert choice.alternatives  # alternatives carry utilities


def test_complex_validation_task_selects_same_model_multi():
    choice = select_strategy(
        profile(complexity=4, needs_validation=True),
        candidates(),
        "BALANCED",
        None,
    )
    assert choice.mode == "SAME_MODEL_MULTI"
    assert choice.expected_quality > 0.80  # validation bonus applied
    assert choice.expected_cost == pytest.approx(0.05 * 2.2)


def test_two_domains_with_validation_selects_multi_model_multi():
    task = profile(
        complexity=4,
        needs_validation=True,
        primary_domain="data",
        secondary_domains=["translation"],
    )
    choice = select_strategy(task, candidates(), "BALANCED", None)
    assert choice.mode == "MULTI_MODEL_MULTI"
    assert choice.expected_quality == pytest.approx(min(1.0, 0.80 + 0.12))


def test_max_efficiency_selects_single_on_borderline():
    task = profile(complexity=4, needs_validation=True, risk_level="medium")
    balanced = select_strategy(task, candidates(), "BALANCED", None)
    efficient = select_strategy(task, candidates(), "MAX_EFFICIENCY", None)
    assert balanced.mode == "SAME_MODEL_MULTI"
    assert efficient.mode == "SINGLE"
    by_mode = {a["mode"]: a for a in efficient.alternatives}
    assert by_mode["SAME_MODEL_MULTI"]["utility"] < by_mode["SINGLE"]["utility"]


def test_budget_too_low_selects_single_with_rationale():
    choice = select_strategy(
        profile(complexity=4, needs_validation=True),
        candidates(),
        "BALANCED",
        0.001,
    )
    assert choice.mode == "SINGLE"
    assert "budget" in choice.rationale.lower()


def test_no_quality_gain_eliminates_fanout_modes():
    choice = select_strategy(
        profile(complexity=2, needs_validation=False),
        candidates(),
        "BALANCED",
        None,
    )
    assert choice.mode == "SINGLE"
    eliminated = {a["mode"]: a["eliminated"] for a in choice.alternatives}
    assert eliminated["SAME_MODEL_MULTI"]  # pure overhead, no gain
    assert eliminated["MULTI_MODEL_MULTI"]


def test_alternatives_carry_utilities_and_expected_values():
    choice = select_strategy(
        profile(complexity=4, needs_validation=True),
        candidates(),
        "MAX_QUALITY",
        None,
    )
    assert isinstance(choice, StrategyChoice)
    modes = {a["mode"] for a in choice.alternatives}
    assert modes == {"SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI"}
    for alternative in choice.alternatives:
        assert isinstance(alternative["utility"], float)
        assert alternative["expected_cost"] >= 0
        assert alternative["expected_latency_s"] >= 0
        assert 0.0 <= alternative["expected_quality"] <= 1.0
    assert choice.rationale and choice.expected_latency_s >= 0
