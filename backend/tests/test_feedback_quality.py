"""Feedback quality: schema, service, API, migration and semantics."""

from __future__ import annotations

try:
    from app.main import app as _app
    from app.api.feedback import router as _feedback_router

    _app.include_router(_feedback_router)
except Exception:
    pass

import importlib.util
import os

import pytest

from app.models import (
    Entitlement,
    Execution,
    ExecutionMode,
    ExecutionStatus,
    OptimizationProfile,
    Organization,
    OrganizationMember,
    Tier,
    User,
)
from app.core.security import hash_password
from app.services.feedback import (
    model_outcomes,
    model_stats,
    record_outcome,
    record_quality_feedback,
    satisfaction_stats,
)


def _make_user(db_session, email="user@test.com", org_name="Org"):
    org = Organization(name=org_name, slug=org_name.lower().replace(" ", "-"), is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(
        email=email,
        hashed_password=hash_password("pass"),
        full_name="User",
        is_active=True,
        is_admin=False,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    db_session.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
    db_session.add(
        Entitlement(
            organization_id=org.id,
            user_id=user.id,
            tier=Tier.BASIC,
            allowed_modes=["SINGLE"],
            limits={},
        )
    )
    db_session.commit()
    return user, org


def _login(client, email="user@test.com"):
    resp = client.post("/auth/login", json={"email": email, "password": "pass"})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _make_execution(db_session, org, user):
    exec_ = Execution(
        organization_id=org.id,
        user_id=user.id,
        status=ExecutionStatus.CREATED,
        mode=ExecutionMode.SINGLE,
        profile=OptimizationProfile.BALANCED,
    )
    db_session.add(exec_)
    db_session.commit()
    db_session.refresh(exec_)
    return exec_


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
def test_model_outcomes_has_quality_columns():
    cols = {c.name for c in model_outcomes.columns}
    assert {"outcome_kind", "user_rating", "accepted", "regenerated", "corrected"}.issubset(cols)


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
def test_rating_stored_and_mean(db_session):
    record_quality_feedback(
        db_session,
        execution_id=1,
        model_id=1,
        domain="code",
        outcome_kind="user",
        success=True,
        user_rating=4,
    )
    record_quality_feedback(
        db_session,
        execution_id=2,
        model_id=1,
        domain="code",
        outcome_kind="user",
        success=True,
        user_rating=2,
    )
    stats = satisfaction_stats(db_session, 1)
    assert stats["n_ratings"] == 2
    assert stats["mean_rating"] == pytest.approx(3.0)


def test_acceptance_rate_math_and_none_at_zero(db_session):
    assert satisfaction_stats(db_session, 999)["acceptance_rate"] is None
    record_quality_feedback(
        db_session, execution_id=1, model_id=2, domain="code", outcome_kind="acceptance", success=True, accepted=True
    )
    record_quality_feedback(
        db_session, execution_id=2, model_id=2, domain="code", outcome_kind="acceptance", success=False, accepted=False
    )
    stats = satisfaction_stats(db_session, 2)
    assert stats["acceptance_rate"] == pytest.approx(0.5)


def test_regeneration_and_correction_rates(db_session):
    record_quality_feedback(
        db_session, execution_id=1, model_id=3, domain="code", outcome_kind="user", success=True, regenerated=True
    )
    record_quality_feedback(
        db_session, execution_id=2, model_id=3, domain="code", outcome_kind="user", success=True, corrected=True
    )
    stats = satisfaction_stats(db_session, 3)
    assert stats["regeneration_rate"] == pytest.approx(0.5)
    assert stats["correction_rate"] == pytest.approx(0.5)


def test_reliability_unchanged_by_negative_user_feedback(db_session):
    record_outcome(db_session, execution_id=1, model_id=4, domain="code", success=True, cost=0.1, latency_ms=100)
    record_outcome(db_session, execution_id=2, model_id=4, domain="code", success=True, cost=0.1, latency_ms=100)
    before_rate = model_stats(db_session, 4)["success_rate"]
    before_decayed = model_stats(db_session, 4)["decayed_success"]
    record_quality_feedback(
        db_session, execution_id=3, model_id=4, domain="code", outcome_kind="user", success=False, user_rating=1
    )
    after_rate = model_stats(db_session, 4)["success_rate"]
    after_decayed = model_stats(db_session, 4)["decayed_success"]
    assert after_rate == before_rate
    assert after_decayed == before_decayed


def test_feedback_does_not_create_duplicate_execution_rows(db_session):
    # service-level: record_quality_feedback does not touch executions
    record_quality_feedback(
        db_session, execution_id=999, model_id=5, domain="code", outcome_kind="user", success=True, user_rating=5
    )
    assert db_session.query(Execution).count() == 0


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------
def test_migration_revision_chain():
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "alembic",
        "versions",
        "0011_feedback_quality.py",
    )
    spec = importlib.util.spec_from_file_location("mig_0011", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0011_feedback_quality"
    assert mod.down_revision == "0010_model_intelligence"


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
def test_unauthenticated_returns_401(client):
    r = client.post("/feedback", json={"execution_id": 1, "rating": 5})
    assert r.status_code == 401


def test_invalid_rating_returns_422(client, db_session):
    user, org = _make_user(db_session)
    exec_ = _make_execution(db_session, org, user)
    record_outcome(db_session, execution_id=exec_.id, model_id=7, domain="code", success=True, cost=0.1, latency_ms=100)
    db_session.commit()
    token = _login(client)
    r = client.post(
        "/feedback",
        json={"execution_id": exec_.id, "rating": 6},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 422


def test_cross_tenant_post_returns_404(client, db_session):
    user1, org1 = _make_user(db_session, email="u1@test.com", org_name="Org1")
    user2, org2 = _make_user(db_session, email="u2@test.com", org_name="Org2")
    exec2 = _make_execution(db_session, org2, user2)
    record_outcome(db_session, execution_id=exec2.id, model_id=7, domain="code", success=True, cost=0.1, latency_ms=100)
    db_session.commit()
    token1 = _login(client, email="u1@test.com")
    r = client.post(
        "/feedback",
        json={"execution_id": exec2.id, "rating": 5},
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert r.status_code == 404


def test_feedback_rating_stored_and_stats_via_api(client, db_session):
    user, org = _make_user(db_session)
    exec_ = _make_execution(db_session, org, user)
    record_outcome(db_session, execution_id=exec_.id, model_id=7, domain="code", success=True, cost=0.1, latency_ms=100)
    db_session.commit()
    token = _login(client)
    r = client.post(
        "/feedback",
        json={"execution_id": exec_.id, "rating": 5, "accepted": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 201
    r2 = client.get("/feedback/models/7/stats", headers={"Authorization": f"Bearer {token}"})
    assert r2.status_code == 200
    body = r2.json()
    assert body["n_ratings"] == 1
    assert body["mean_rating"] == 5.0