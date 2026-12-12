"""Append-only feedback store and honest aggregate computations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from app.models import Model, Provider
from app.services.feedback import (
    model_outcomes,
    model_stats,
    recompute_aggregates,
    record_outcome,
)


def _record(db, *, model_id=1, domain="code", success=True, cost=0.1, latency_ms=100, **kwargs):
    record_outcome(
        db,
        execution_id=1,
        model_id=model_id,
        domain=domain,
        success=success,
        cost=cost,
        latency_ms=latency_ms,
        **kwargs,
    )


def test_record_outcome_is_append_only(db_session):
    _record(db_session)
    _record(db_session, success=False)
    assert model_stats(db_session, 1)["n"] == 2
    _record(db_session)
    assert model_stats(db_session, 1)["n"] == 3


def test_success_rate_confidence_and_domain_filter(db_session):
    for success in (True, True, True, False):
        _record(db_session, domain="code", success=success)
    _record(db_session, domain="math", success=True)

    code = model_stats(db_session, 1, domain="code")
    assert code["n"] == 4
    assert code["success_rate"] == pytest.approx(0.75)
    assert code["confidence"] == pytest.approx(4 / 30)
    assert model_stats(db_session, 1)["n"] == 5
    assert model_stats(db_session, 1, domain="missing")["n"] == 0


def test_provider_error_excluded_from_quality_but_lowers_availability(db_session):
    _record(db_session, success=True, provider_error=False)
    _record(db_session, success=False, provider_error=True)
    stats = model_stats(db_session, 1)

    assert stats["n"] == 2
    assert stats["quality_n"] == 1
    assert stats["success_rate"] == 1.0
    assert stats["decayed_success"] == 1.0
    assert stats["availability"] == pytest.approx(0.5)
    assert stats["provider_error_rate"] == pytest.approx(0.5)
    assert stats["provider_error_n"] == 1


def test_decayed_success_halves_weight_at_30_days(db_session):
    model_stats(db_session, 1)  # ensure the on-demand table exists before raw inserts
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=30)
    db_session.execute(
        model_outcomes.insert().values(
            model_id=1,
            domain="code",
            success=True,
            provider_error=False,
            cost=0.1,
            latency_ms=100,
            created_at=now,
        )
    )
    db_session.execute(
        model_outcomes.insert().values(
            model_id=1,
            domain="code",
            success=False,
            provider_error=False,
            cost=0.1,
            latency_ms=100,
            created_at=old,
        )
    )
    db_session.commit()
    assert model_stats(db_session, 1)["decayed_success"] == pytest.approx(1 / 1.5)

    db_session.execute(
        model_outcomes.insert().values(
            model_id=2,
            domain="code",
            success=False,
            provider_error=False,
            cost=0.1,
            latency_ms=100,
            created_at=now,
        )
    )
    db_session.execute(
        model_outcomes.insert().values(
            model_id=2,
            domain="code",
            success=True,
            provider_error=False,
            cost=0.1,
            latency_ms=100,
            created_at=old,
        )
    )
    db_session.commit()
    assert model_stats(db_session, 2)["decayed_success"] == pytest.approx(0.5 / 1.5)


def test_p50_p95_latency_and_last_at(db_session):
    for latency in (100, 200, 300, 400, 1000):
        _record(db_session, latency_ms=latency)
    stats = model_stats(db_session, 1)
    assert stats["p50_latency_ms"] == 300
    assert stats["p95_latency_ms"] == 1000
    assert stats["last_at"] is not None


def test_avg_cost_and_cost_per_success_math(db_session):
    for success, cost in ((True, 0.1), (True, 0.3), (False, 0.2)):
        _record(db_session, success=success, cost=cost)
    stats = model_stats(db_session, 1)
    assert stats["avg_cost"] == pytest.approx(0.2)
    assert stats["success_rate"] == pytest.approx(2 / 3)
    assert stats["cost_per_success"] == pytest.approx(0.2 / (2 / 3))


def test_cost_per_success_uses_floor_and_none_without_success(db_session):
    _record(db_session, success=True, cost=0.05)
    for _ in range(99):
        _record(db_session, success=False, cost=0.05)
    assert model_stats(db_session, 1)["cost_per_success"] == pytest.approx(0.05 / 0.05)

    _record(db_session, model_id=2, success=False, cost=0.5)
    none_success = model_stats(db_session, 2)
    assert none_success["success_rate"] == 0.0
    assert none_success["cost_per_success"] is None


def test_empty_stats_are_honest(db_session):
    stats = model_stats(db_session, 404)
    assert stats["n"] == 0
    for key in (
        "success_rate",
        "decayed_success",
        "p50_latency_ms",
        "p95_latency_ms",
        "avg_cost",
        "cost_per_success",
        "availability",
        "last_at",
    ):
        assert stats[key] is None
    assert stats["confidence"] == 0.0


def test_recompute_aggregates_writes_stats_snapshot(db_session):
    provider = Provider(name="provider", kind="openai-compatible", is_enabled=True)
    db_session.add(provider)
    db_session.flush()
    model = Model(provider_id=provider.id, name="model", is_enabled=True, is_verified=True)
    db_session.add(model)
    db_session.commit()

    _record(db_session, model_id=model.id, success=True)
    assert recompute_aggregates(db_session, model_id=model.id) == 1
    db_session.refresh(model)
    assert model.extra["stats"]["n"] == 1
    assert model.extra["stats"]["success_rate"] == 1.0

    assert recompute_aggregates(db_session) == 1
    assert recompute_aggregates(db_session, model_id=9999) == 0
