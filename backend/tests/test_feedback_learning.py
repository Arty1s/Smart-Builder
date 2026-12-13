"""Learning-grade quality history (quality_history, user_affinity)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.models import Execution, ExecutionMode, ExecutionStatus, OptimizationProfile, Organization, User
from app.services.feedback import (
    model_outcomes,
    quality_history,
    quality_history_for_models,
    record_outcome,
    record_quality_feedback,
    user_affinity,
)


def _qf(db, *, model_id=1, domain="code", outcome_kind="validation", success=True, **kw):
    record_quality_feedback(
        db,
        execution_id=kw.pop("execution_id", 1),
        model_id=model_id,
        domain=domain,
        outcome_kind=outcome_kind,
        success=success,
        **kw,
    )


def test_validation_pass_raises_score_vs_prior(db_session):
    before = quality_history(db_session, 1)
    assert before["quality_score"] == pytest.approx(0.55)
    assert before["raw_score"] is None
    _qf(db_session, outcome_kind="validation", success=True)
    after = quality_history(db_session, 1)
    assert after["quality_score"] > before["quality_score"]
    assert after["raw_score"] == pytest.approx(1.0)


def test_rejection_lowers_score(db_session):
    before = quality_history(db_session, 2)
    _qf(db_session, model_id=2, outcome_kind="acceptance", success=False, accepted=False)
    after = quality_history(db_session, 2)
    assert after["quality_score"] < before["quality_score"]
    assert after["quality_score"] < 0.55


def test_rating_ordering(db_session):
    _qf(db_session, model_id=10, outcome_kind="user", success=True, user_rating=5)
    _qf(db_session, model_id=11, outcome_kind="user", success=True, user_rating=1)
    high = quality_history(db_session, 10)
    low = quality_history(db_session, 11)
    assert high["quality_score"] > low["quality_score"]


def test_provider_error_rows_ignored(db_session):
    _qf(db_session, model_id=20, outcome_kind="validation", success=True)
    before = quality_history(db_session, 20)
    # record_outcome provider_error row (would otherwise be execution evidence)
    record_outcome(
        db_session,
        execution_id=1,
        model_id=20,
        domain="code",
        success=False,
        cost=0.1,
        latency_ms=100,
        provider_error=True,
    )
    after = quality_history(db_session, 20)
    assert after["quality_score"] == pytest.approx(before["quality_score"])
    assert after["n_evidence"] == before["n_evidence"]

    # raw provider_error row of a counted kind
    db_session.execute(
        model_outcomes.insert().values(
            model_id=20,
            domain="code",
            success=False,
            provider_error=True,
            outcome_kind="validation",
            created_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()
    after2 = quality_history(db_session, 20)
    assert after2["quality_score"] == pytest.approx(before["quality_score"])


def test_regeneration_only_changes_nothing(db_session):
    before = quality_history(db_session, 30)
    _qf(db_session, model_id=30, outcome_kind="user", success=True, regenerated=True)
    after = quality_history(db_session, 30)
    assert after["quality_score"] == pytest.approx(before["quality_score"])
    assert after["n_evidence"] == 0
    assert after["raw_score"] is None


def test_correction_only_changes_nothing(db_session):
    before = quality_history(db_session, 31)
    _qf(db_session, model_id=31, outcome_kind="user", success=True, corrected=True)
    after = quality_history(db_session, 31)
    assert after["quality_score"] == pytest.approx(before["quality_score"])
    assert after["n_evidence"] == 0


def test_decay_old_less_than_fresh(db_session):
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=30)
    db_session.execute(
        model_outcomes.insert().values(
            model_id=40,
            domain="code",
            success=True,
            provider_error=False,
            outcome_kind="validation",
            created_at=old,
        )
    )
    db_session.execute(
        model_outcomes.insert().values(
            model_id=41,
            domain="code",
            success=True,
            provider_error=False,
            outcome_kind="validation",
            created_at=now,
        )
    )
    db_session.commit()
    old_score = quality_history(db_session, 40)["quality_score"]
    fresh_score = quality_history(db_session, 41)["quality_score"]
    assert fresh_score > old_score


def test_complexity_stratum_isolation(db_session):
    _qf(db_session, model_id=50, domain="coding@complex", outcome_kind="validation", success=True)
    _qf(db_session, model_id=50, domain="coding@simple", outcome_kind="validation", success=False)
    complex_q = quality_history(db_session, 50, domain="coding", complexity="complex")
    simple_q = quality_history(db_session, 50, domain="coding", complexity="simple")
    overall = quality_history(db_session, 50, domain="coding")
    assert complex_q["raw_score"] == pytest.approx(1.0)
    assert simple_q["raw_score"] == pytest.approx(0.0)
    assert overall["n_evidence"] == 2


def test_domain_isolation(db_session):
    _qf(db_session, model_id=60, domain="code", outcome_kind="validation", success=True)
    _qf(db_session, model_id=60, domain="math", outcome_kind="validation", success=False)
    code_q = quality_history(db_session, 60, domain="code")
    math_q = quality_history(db_session, 60, domain="math")
    assert code_q["raw_score"] == pytest.approx(1.0)
    assert math_q["raw_score"] == pytest.approx(0.0)


def test_org_scoping(db_session):
    org1 = Organization(name="O1", slug="o1", is_active=True)
    org2 = Organization(name="O2", slug="o2", is_active=True)
    db_session.add_all([org1, org2])
    db_session.flush()
    u1 = User(email="u1@test.com", hashed_password="x", full_name="U1", is_active=True, organization_id=org1.id)
    u2 = User(email="u2@test.com", hashed_password="x", full_name="U2", is_active=True, organization_id=org2.id)
    db_session.add_all([u1, u2])
    db_session.flush()
    org1.owner_id = u1.id
    org2.owner_id = u2.id
    db_session.commit()

    exec1 = Execution(organization_id=org1.id, user_id=u1.id, status=ExecutionStatus.CREATED, mode=ExecutionMode.SINGLE, profile=OptimizationProfile.BALANCED)
    exec2 = Execution(organization_id=org2.id, user_id=u2.id, status=ExecutionStatus.CREATED, mode=ExecutionMode.SINGLE, profile=OptimizationProfile.BALANCED)
    db_session.add_all([exec1, exec2])
    db_session.commit()

    db_session.execute(
        model_outcomes.insert().values(
            model_id=70,
            execution_id=exec1.id,
            domain="code",
            success=True,
            provider_error=False,
            outcome_kind="validation",
            created_at=datetime.now(timezone.utc),
        )
    )
    db_session.execute(
        model_outcomes.insert().values(
            model_id=70,
            execution_id=exec2.id,
            domain="code",
            success=False,
            provider_error=False,
            outcome_kind="validation",
            created_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()

    org1_q = quality_history(db_session, 70, organization_id=org1.id)
    org2_q = quality_history(db_session, 70, organization_id=org2.id)
    global_q = quality_history(db_session, 70)
    assert org1_q["n_evidence"] == 1
    assert org1_q["raw_score"] == pytest.approx(1.0)
    assert org2_q["n_evidence"] == 1
    assert org2_q["raw_score"] == pytest.approx(0.0)
    assert global_q["n_evidence"] == 2


def test_sparse_evidence_shrunk(db_session):
    _qf(db_session, model_id=80, outcome_kind="validation", success=True)
    q = quality_history(db_session, 80)
    assert q["raw_score"] == pytest.approx(1.0)
    assert q["quality_score"] < 1.0
    assert q["confidence"] < 0.5
    assert q["n_evidence"] == 1


def test_user_affinity_none_then_positive(db_session):
    # no events
    assert user_affinity(db_session, 1, 90)["affinity"] is None
    # create execution for user 1
    org = Organization(name="O", slug="o", is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(email="u@test.com", hashed_password="x", full_name="U", is_active=True, organization_id=org.id)
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    db_session.commit()
    exec_ = Execution(organization_id=org.id, user_id=user.id, status=ExecutionStatus.CREATED, mode=ExecutionMode.SINGLE, profile=OptimizationProfile.BALANCED)
    db_session.add(exec_)
    db_session.commit()

    # one accept -> None (parsimony)
    record_quality_feedback(
        db_session, execution_id=exec_.id, model_id=90, domain="code",
        outcome_kind="acceptance", success=True, accepted=True,
    )
    ua = user_affinity(db_session, user.id, 90)
    assert ua["affinity"] is None
    assert ua["n"] == 1

    # second accept -> positive
    record_quality_feedback(
        db_session, execution_id=exec_.id, model_id=90, domain="code",
        outcome_kind="acceptance", success=True, accepted=True,
    )
    ua2 = user_affinity(db_session, user.id, 90)
    assert ua2["affinity"] is not None
    assert ua2["affinity"] > 0.5
    assert ua2["n"] == 2


def test_batch_helper_returns_all_ids(db_session):
    _qf(db_session, model_id=100, outcome_kind="validation", success=True)
    _qf(db_session, model_id=101, outcome_kind="validation", success=False)
    result = quality_history_for_models(db_session, [100, 101, 102], domain="code")
    assert set(result.keys()) == {100, 101, 102}
    assert result[100]["raw_score"] == pytest.approx(1.0)
    assert result[101]["raw_score"] == pytest.approx(0.0)
    assert result[102]["raw_score"] is None


# --------------------------------------------------------------------------- #
# P1: feedback must actually influence canonical routing decisions
# --------------------------------------------------------------------------- #


def _seed_org_user_exec(db_session, slug="p1-org"):
    org = Organization(name="P1", slug=slug, is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(email=f"{slug}@test.com", hashed_password="x", full_name="P1", is_active=True, organization_id=org.id)
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    db_session.commit()
    ex = Execution(organization_id=org.id, user_id=user.id, status=ExecutionStatus.CREATED,
                   mode=ExecutionMode.SINGLE, profile=OptimizationProfile.BALANCED)
    db_session.add(ex)
    db_session.commit()
    return org, user, ex


def _cand(mid, name, bench):
    return {
        "model_id": name, "id": mid, "enabled": True,
        "provider": {"enabled": True, "healthy": True},
        "capabilities": ["coding"], "context_window": 128000,
        "supports_tools": True, "bench_score": bench, "latency_ms": 500,
        "input_cost_per_1m": 1.0, "output_cost_per_1m": 2.0,
    }


def _analysis():
    from app.services.analyzer import TaskAnalysis

    return TaskAnalysis.model_validate(dict(
        intent="implement feature", task_category="coding", complexity=3,
        required_capabilities=["coding"], required_tools=[],
        expected_deliverable="code", context_tokens_estimate=2000,
        execution_budget_usd=10.0, recommended_mode="SINGLE",
    ))


def test_feedback_flips_canonical_router_pick(db_session):
    from app.services.router import ModelRouter

    org, user, ex = _seed_org_user_exec(db_session, "flip-org")
    # Model 201 (bench .90) has repeatedly REJECTED deliverables; model 202
    # (bench .80) repeatedly accepted. Domain "software" = coding category.
    for _ in range(6):
        record_quality_feedback(db_session, execution_id=ex.id, model_id=201, domain="software",
                                outcome_kind="acceptance", success=False, accepted=False)
        record_quality_feedback(db_session, execution_id=ex.id, model_id=202, domain="software",
                                outcome_kind="acceptance", success=True, accepted=True)
    cands = [_cand(201, "benchking", 0.90), _cand(202, "steady", 0.80)]
    # Without session/feedback: benchmark decides.
    plain = ModelRouter.route(_analysis(), [], "BALANCED", None,
                              [dict(c) for c in cands], strategy="BALANCED")
    assert plain.selected_model_id == "benchking"
    # With session + org: historical quality (confidence-weighted) flips it.
    learned = ModelRouter.route(_analysis(), [], "BALANCED", None,
                                [dict(c) for c in cands], strategy="BALANCED",
                                db_session=db_session, organization_id=org.id, user_id=user.id)
    assert learned.selected_model_id == "steady"
    bd = learned.score_breakdown["benchking"]
    assert bd["quality_history_score"] == pytest.approx(0.0)
    assert bd["quality_history_confidence"] > 0.5


def test_provider_error_history_cannot_lower_quality(db_session):
    from app.services.router import ModelRouter

    org, user, ex = _seed_org_user_exec(db_session, "perr-org")
    for _ in range(6):
        record_outcome(db_session, execution_id=ex.id, model_id=211, domain="software",
                       success=False, cost=0.1, latency_ms=900, provider_error=True)
    cands = [_cand(211, "benchking", 0.90), _cand(212, "steady", 0.80)]
    learned = ModelRouter.route(_analysis(), [], "BALANCED", None,
                                [dict(c) for c in cands], strategy="BALANCED",
                                db_session=db_session, organization_id=org.id, user_id=user.id)
    # Provider failures are excluded from quality evidence: no blend, bench wins.
    assert learned.selected_model_id == "benchking"
    assert learned.score_breakdown["benchking"]["quality_history_score"] is None


def test_other_org_feedback_does_not_influence(db_session):
    from app.services.router import ModelRouter

    org1, user1, ex1 = _seed_org_user_exec(db_session, "victim-org")
    org2, user2, ex2 = _seed_org_user_exec(db_session, "other-org")
    # Model 221 is hated in org2 only; org1 routing must be unaffected.
    for _ in range(6):
        record_quality_feedback(db_session, execution_id=ex2.id, model_id=221, domain="software",
                                outcome_kind="acceptance", success=False, accepted=False)
    cands = [_cand(221, "benchking", 0.90), _cand(222, "steady", 0.80)]
    learned = ModelRouter.route(_analysis(), [], "BALANCED", None,
                                [dict(c) for c in cands], strategy="BALANCED",
                                db_session=db_session, organization_id=org1.id, user_id=user1.id)
    assert learned.selected_model_id == "benchking"
    assert learned.score_breakdown["benchking"]["quality_history_score"] is None