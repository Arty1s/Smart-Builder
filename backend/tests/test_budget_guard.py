"""Atomic budget guard -- overspend, idempotency, reconciliation, pricing."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.db import SessionLocal
from app.services import usage
from app.services.eligibility import BUDGET_ASSUMPTION, filter_eligible
from app.services.model_profile import ModelProfile
from app.services.budget_guard import (
    BudgetExceeded,
    PricingUnavailable,
    ReservationNotFound,
    balance,
    budget_adjustments,
    reconcile,
    require_estimated_cost,
    require_price,
    reserve,
    set_budget,
)


def _priced(input_cost=10.0, output_cost=30.0):
    return SimpleNamespace(input_cost=input_cost, output_cost=output_cost, extra={})


def _adjustment_count(db, reservation_id):
    return db.execute(
        select(func.count())
        .select_from(budget_adjustments)
        .where(budget_adjustments.c.reservation_id == reservation_id)
    ).scalar_one()


def test_budget_exceeded_is_typed_with_http_402_and_fields():
    error = BudgetExceeded(
        "budget exceeded", scope="org", scope_id=7, requested=0.5, remaining=0.1
    )
    assert error.status_code == 402
    assert (error.scope, error.scope_id) == ("org", 7)
    assert error.requested == 0.5
    assert error.remaining == 0.1
    assert isinstance(error, Exception)

    set_budget(SessionLocal(), scope="org", scope_id="typed-org", limit_usd=0.10)
    session = SessionLocal()
    with pytest.raises(BudgetExceeded) as caught:
        reserve(session, org_id="typed-org", user_id=None, amount_usd=0.20, execution_id=1)
    assert caught.value.status_code == 402
    assert caught.value.scope == "org"
    assert caught.value.requested == 0.20
    assert caught.value.remaining == 0.10
    session.close()


def test_reserve_atomic_under_10_threads_cannot_overspend(threaded_sessions, capsys):
    """4 x $0.25 fit a $1.00 ledger; the other 6 threads must be rejected."""
    set_budget(threaded_sessions(), scope="org", scope_id="atomic-org", limit_usd=1.00)

    succeeded: list[float] = []
    rejected: list[BudgetExceeded] = []
    barrier = threading.Barrier(10)

    def worker(index: int) -> None:
        session = threaded_sessions()
        try:
            barrier.wait()  # maximise contention on the same ledger row
            reservation = reserve(
                session,
                org_id="atomic-org",
                user_id=None,
                amount_usd=0.25,
                execution_id=9000 + index,
            )
            succeeded.append(reservation.amount_usd)
        except BudgetExceeded as exc:
            rejected.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()

    snapshot = balance(threaded_sessions(), scope="org", scope_id="atomic-org")
    total = round(sum(succeeded), 6)
    print(
        "ATOMICITY: succeeded=%d rejected=%d reserved=%.6f limit=%.6f remaining=%.6f"
        % (len(succeeded), len(rejected), total, snapshot["limit_usd"], snapshot["remaining_usd"])
    )
    assert len(succeeded) == 4
    assert len(rejected) == 6
    assert total == pytest.approx(1.00)
    assert snapshot["limit_usd"] == pytest.approx(1.00)
    assert snapshot["remaining_usd"] == pytest.approx(0.00)
    assert all(exc.requested == 0.25 and exc.remaining >= 0.0 for exc in rejected)
    assert "ATOMICITY: succeeded=4 rejected=6 reserved=1.000000" in capsys.readouterr().out


def test_reserve_is_idempotent_by_execution_and_scope(db_session):
    set_budget(db_session, scope="org", scope_id="idem-org", limit_usd=2.00)
    # User ledgers are org-qualified (SEC3-006): "org:user".
    set_budget(db_session, scope="user", scope_id="idem-org:11", limit_usd=2.00)
    first = reserve(
        db_session, org_id="idem-org", user_id=11, amount_usd=0.30, execution_id=4242
    )
    second = reserve(
        db_session, org_id="idem-org", user_id=11, amount_usd=0.30, execution_id=4242
    )
    assert first.id == second.id
    assert first.reservation_key == second.reservation_key
    assert "exec:4242" in first.reservation_key
    snap = balance(db_session, scope="org", scope_id="idem-org")
    assert snap["reserved_usd"] == pytest.approx(0.30)
    # A different execution id is a distinct reservation.
    third = reserve(
        db_session, org_id="idem-org", user_id=11, amount_usd=0.30, execution_id=4243
    )
    assert third.id != first.id
    assert balance(db_session, scope="org", scope_id="idem-org")["reserved_usd"] == pytest.approx(0.60)


def test_multi_scope_reserve_checks_both_scopes(db_session):
    set_budget(db_session, scope="org", scope_id="multi-org", limit_usd=1.00)
    set_budget(db_session, scope="user", scope_id="multi-org:multi-user", limit_usd=0.20)
    with pytest.raises(BudgetExceeded) as caught:
        reserve(
            db_session,
            org_id="multi-org",
            user_id="multi-user",
            amount_usd=0.50,
            execution_id=77,
        )
    assert caught.value.scope == "user"
    assert caught.value.remaining == pytest.approx(0.20)
    # The org UPDATE was rolled back: no partial reservation.
    assert balance(db_session, scope="org", scope_id="multi-org")["reserved_usd"] == 0.0
    assert balance(db_session, scope="user", scope_id="multi-org:multi-user")["reserved_usd"] == 0.0


def test_reconcile_clamps_actual_and_releases_remainder(db_session):
    set_budget(db_session, scope="org", scope_id="recon-org", limit_usd=1.00)
    reservation = reserve(
        db_session, org_id="recon-org", user_id=None, amount_usd=0.40, execution_id=5
    )
    result = reconcile(db_session, reservation.id, actual_usd=0.90)
    assert result["status"] == "reconciled"
    assert result["reserved_usd"] == pytest.approx(0.40)
    assert result["actual_usd"] == pytest.approx(0.40)  # clamped
    assert result["released_usd"] == pytest.approx(0.00)
    assert result["adjustment_written"] is True
    snap = balance(db_session, scope="org", scope_id="recon-org")
    assert snap["reserved_usd"] == pytest.approx(0.00)
    assert snap["spent_usd"] == pytest.approx(0.40)
    assert snap["remaining_usd"] == pytest.approx(0.60)
    assert _adjustment_count(db_session, reservation.id) == 1

    second = reserve(
        db_session, org_id="recon-org", user_id=None, amount_usd=0.40, execution_id=6
    )
    partial = reconcile(db_session, second.id, actual_usd=0.25)
    assert partial["actual_usd"] == pytest.approx(0.25)
    assert partial["released_usd"] == pytest.approx(0.15)
    snap = balance(db_session, scope="org", scope_id="recon-org")
    assert snap["spent_usd"] == pytest.approx(0.65)
    assert snap["remaining_usd"] == pytest.approx(0.35)


def test_reconcile_second_call_is_no_op(db_session):
    set_budget(db_session, scope="org", scope_id="no-op-org", limit_usd=1.00)
    reservation = reserve(
        db_session, org_id="no-op-org", user_id=None, amount_usd=0.50, execution_id=8
    )
    first = reconcile(db_session, reservation.id, actual_usd=0.20)
    before = balance(db_session, scope="org", scope_id="no-op-org")
    again = reconcile(db_session, reservation.id, actual_usd=0.99)
    after = balance(db_session, scope="org", scope_id="no-op-org")
    assert again["adjustment_written"] is False
    assert "no-op" in again["note"]
    assert again["actual_usd"] == first["actual_usd"] == pytest.approx(0.20)
    assert before == after
    assert _adjustment_count(db_session, reservation.id) == 1
    with pytest.raises(ReservationNotFound):
        reconcile(db_session, 999999, actual_usd=0.01)


def test_require_estimated_cost_uses_known_prices_only():
    estimate = require_estimated_cost(
        _priced(), hard_budget=True, tokens_in=2000, tokens_out=800
    )
    assert estimate == pytest.approx(0.02 + 0.024)

    profile = _priced(input_cost=None, output_cost=30.0)
    assert require_estimated_cost(
        profile, hard_budget=True, tokens_in=2000, tokens_out=800
    ) is None
    assert "assumptions" not in profile.extra  # hard budget must not soften the exclusion


def test_require_estimated_cost_soft_budget_flags_assumption():
    profile = _priced(input_cost=None, output_cost=None)
    assert require_estimated_cost(
        profile, hard_budget=False, tokens_in=2000, tokens_out=800
    ) is None
    assert "budget check skipped: pricing unknown" in profile.extra["assumptions"]
    require_estimated_cost(profile, hard_budget=False, tokens_in=1, tokens_out=1)
    assert profile.extra["assumptions"].count("budget check skipped: pricing unknown") == 1


def test_pricing_unavailable_is_typed_for_strict_callers():
    with pytest.raises(PricingUnavailable) as caught:
        require_price(_priced(input_cost=None))
    assert caught.value.status_code == 422
    assert require_price(_priced()) == (10.0, 30.0)


def _profile(model_id, *, input_cost=None, output_cost=None):
    return ModelProfile(
        model_id=model_id,
        name=f"model-{model_id}",
        display_name=f"model-{model_id}",
        provider_id=1,
        provider_name="provider-a",
        status="active",
        enabled=True,
        healthy=True,
        input_cost=input_cost,
        output_cost=output_cost,
    )


def test_hard_budget_excludes_unknown_pricing_with_exact_reason():
    priced = _profile(1, input_cost=10.0, output_cost=30.0)
    unpriced = _profile(2)
    eligible, rejected = filter_eligible(
        [priced, unpriced], budget=1.0, hard_budget=True
    )
    assert [profile.model_id for profile in eligible] == [1]
    assert len(rejected) == 1
    assert rejected[0].model_id == 2
    assert "unknown pricing with hard budget" in rejected[0].reasons
    assert "assumptions" not in unpriced.extra


def test_non_hard_budget_still_allows_unknown_pricing():
    unpriced = _profile(3)
    eligible, rejected = filter_eligible([unpriced], budget=1.0, hard_budget=False)
    assert [profile.model_id for profile in eligible] == [3]
    assert rejected == []
    assert BUDGET_ASSUMPTION in unpriced.extra["assumptions"]


def test_hard_budget_without_explicit_budget_also_excludes_unknown_pricing():
    eligible, rejected = filter_eligible([_profile(4)], hard_budget=True)
    assert eligible == []
    assert rejected[0].reasons == ["unknown pricing with hard budget"]


def test_usage_hooks_delegate_without_changing_existing_behaviour(db_session):
    set_budget(db_session, scope="org", scope_id="hook-org", limit_usd=1.00)
    reservation = usage.reserve(
        db_session, org_id="hook-org", user_id=None, amount_usd=0.25, execution_id=31
    )
    assert reservation.amount_usd == pytest.approx(0.25)
    result = usage.reconcile(db_session, reservation.id, actual_usd=0.10)
    assert result["actual_usd"] == pytest.approx(0.10)
    # $0.25 reserved, $0.10 actually spent, $0.15 released back.
    assert balance(db_session, scope="org", scope_id="hook-org")["remaining_usd"] == pytest.approx(0.90)
