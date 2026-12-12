"""Feedback bias controls -- Wilson intervals, strata, drift, exploration."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.services.budget_guard import budget_reservations
from app.services.feedback import (
    drift_flag,
    exploration_slots,
    model_outcomes,
    model_stats,
    parse_domain,
    record_outcome,
    wilson_interval,
)


def _record(db, *, model_id=1, domain="coding", success=True, complexity=None, **kwargs):
    record_outcome(
        db,
        execution_id=1,
        model_id=model_id,
        domain=domain,
        success=success,
        cost=0.01,
        latency_ms=100,
        complexity=complexity,
        **kwargs,
    )


def test_wilson_interval_known_numeric_values():
    ten = wilson_interval(5, 10)
    hundred = wilson_interval(50, 100)
    assert ten[0] == pytest.approx(0.236593, abs=1e-6)
    assert ten[1] == pytest.approx(0.763407, abs=1e-6)
    assert hundred[0] == pytest.approx(0.403832, abs=1e-6)
    assert hundred[1] == pytest.approx(0.596168, abs=1e-6)
    assert wilson_interval(0, 0) is None
    assert wilson_interval(3, 4)[0] < 0.75 < wilson_interval(3, 4)[1]


def test_wilson_interval_narrows_with_sample_size():
    small = wilson_interval(5, 10)
    large = wilson_interval(50, 100)
    small_width = small[1] - small[0]
    large_width = large[1] - large[0]
    print(
        "WILSON: n=10 [%.6f, %.6f] width=%.6f; n=100 [%.6f, %.6f] width=%.6f"
        % (*small, small_width, *large, large_width)
    )
    assert large_width < small_width
    assert small_width == pytest.approx(0.526814, abs=1e-6)
    assert large_width == pytest.approx(0.192336, abs=1e-6)


def test_model_stats_exposes_wilson_interval(db_session):
    for success in (True, True, True, False):
        _record(db_session, success=success)
    stats = model_stats(db_session, 1)
    assert stats["success_rate"] == pytest.approx(0.75)
    assert stats["wilson_95"] == pytest.approx(wilson_interval(3, 4))
    assert stats["success_rate_ci95_low"] == pytest.approx(wilson_interval(3, 4)[0])
    assert stats["success_rate_ci95_high"] == pytest.approx(wilson_interval(3, 4)[1])
    assert model_stats(db_session, 404)["wilson_95"] is None


def test_parse_domain_complexity_suffix():
    assert parse_domain("coding@complex") == ("coding", "complex")
    assert parse_domain("math@simple") == ("math", "simple")
    assert parse_domain("coding@medium") == ("coding", "medium")
    assert parse_domain("coding") == ("coding", None)
    assert parse_domain("coding@unknown") == ("coding@unknown", None)
    assert parse_domain(None) == (None, None)


def test_record_outcome_persists_complexity_in_domain_suffix(db_session):
    _record(db_session, complexity="complex", success=True)
    domains = [
        row[0]
        for row in db_session.execute(select(model_outcomes.c.domain)).all()
    ]
    assert domains == ["coding@complex"]
    assert model_stats(db_session, 1, domain="coding")["n"] == 1
    assert model_stats(db_session, 1, domain="coding", complexity="complex")["n"] == 1
    assert model_stats(db_session, 1, domain="coding", complexity="simple")["n"] == 0
    assert model_stats(db_session, 1, complexity="complex")["n"] == 1


def test_complexity_strata_separate_success_rates(db_session):
    for _ in range(2):
        _record(db_session, complexity="simple", success=True)
        _record(db_session, complexity="complex", success=False)
    _record(db_session, complexity="medium", success=True)
    assert model_stats(db_session, 1, complexity="simple")["success_rate"] == 1.0
    assert model_stats(db_session, 1, complexity="complex")["success_rate"] == 0.0
    assert model_stats(db_session, 1, complexity="medium")["success_rate"] == 1.0
    assert model_stats(db_session, 1, domain="coding")["success_rate"] == pytest.approx(3 / 5)


def test_drift_flag_triggers_on_synthetic_success_drop(db_session):
    for _ in range(20):
        _record(db_session, model_id=1, success=True)
    for _ in range(20):
        _record(db_session, model_id=1, success=False)
    assert drift_flag(db_session, 1) is True
    assert drift_flag(db_session, 1, domain="coding") is True
    assert drift_flag(db_session, 1, domain="other") is False

    # Symmetric improvement is drift too (absolute delta).
    for _ in range(20):
        _record(db_session, model_id=2, success=False)
    for _ in range(20):
        _record(db_session, model_id=2, success=True)
    assert drift_flag(db_session, 2) is True


def test_drift_flag_requires_enough_samples_and_delta(db_session):
    for _ in range(8):
        _record(db_session, model_id=1, success=True)
    for _ in range(8):
        _record(db_session, model_id=1, success=False)
    assert drift_flag(db_session, 1) is False  # windows below min_n=10

    for _ in range(20):
        _record(db_session, model_id=2, success=True)
    for index in range(20):
        _record(db_session, model_id=2, success=(index != 0))  # delta 0.05
    assert drift_flag(db_session, 2) is False


def _candidate(model_id, n, cost=0.01, expected_cost=0.01):
    return {
        "model_id": model_id,
        "stats": {"n": n},
        "expected_cost": expected_cost,
        "cost": cost,
    }


def test_exploration_slots_returns_at_most_one_low_traffic_authorized_model():
    authorized = [
        _candidate(1, n=100),  # high traffic
        _candidate(2, n=2),
        _candidate(3, n=3),
    ]
    slots = exploration_slots(authorized, budget=1.0, epsilon=0.1)
    assert len(slots) <= 1
    assert slots and slots[0] in authorized
    assert slots[0]["model_id"] == 2  # lowest traffic wins the single slot
    assert exploration_slots(authorized, budget=1.0, epsilon=0.0) == []


def test_exploration_slots_respects_budget_and_does_not_increase_spend(db_session):
    before_reservations = db_session.execute(
        select(func.count()).select_from(budget_reservations)
    ).scalar_one()
    authorized = [
        _candidate(10, n=1, expected_cost=5.00),  # over budget -> skipped
        _candidate(11, n=40, expected_cost=0.01),  # high traffic -> skipped
        _candidate(12, n=5, expected_cost=0.02),  # eligible
    ]
    slots = exploration_slots(authorized, budget=0.05, epsilon=0.1)
    assert len(slots) == 1
    assert slots[0]["model_id"] == 12
    assert exploration_slots(authorized, budget=0.01, epsilon=0.1) == []
    after_reservations = db_session.execute(
        select(func.count()).select_from(budget_reservations)
    ).scalar_one()
    assert before_reservations == after_reservations == 0
