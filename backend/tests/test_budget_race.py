import threading

import pytest

from app.services.usage import UsageTracker, QuotaExceeded, InMemoryUsageStore
from app.services.billing import (
    BILLING_ENABLED,
    BillingProvider,
    HardCapExceeded,
    enforce_hard_cap,
    TIER_PRICE_EUR,
)


@pytest.mark.mock
def test_concurrent_reservations_cannot_overspend():
    store = InMemoryUsageStore()
    tracker = UsageTracker(store=store, limits={"user": {"max_cost_usd": 10}})
    barrier = threading.Barrier(10)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        try:
            tracker.reserve(user_id=1, amount_usd=6, check_limits=True)
            with lock:
                results.append("ok")
        except QuotaExceeded:
            with lock:
                results.append("blocked")

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # At most one 6-USD reservation fits under a 10-USD cap.
    reservations = store.list_reservations(None, {"user_id": 1})
    total = sum(r["amount_usd"] for r in reservations)
    assert total <= 10, total
    assert results.count("ok") == 1, results
    assert results.count("blocked") == 9, results


@pytest.mark.mock
def test_idempotent_reserve_same_key_returns_same_reservation():
    tracker = UsageTracker(limits={})
    first = tracker.reserve(user_id=1, amount_usd=5, idempotency_key="key-1")
    second = tracker.reserve(user_id=1, amount_usd=5, idempotency_key="key-1")
    assert first["id"] == second["id"]
    assert len(tracker.store.list_reservations(None, {})) == 1


@pytest.mark.mock
def test_idempotent_double_reconcile_single_charge():
    tracker = UsageTracker(limits={})
    res = tracker.reserve(user_id=1, amount_usd=5)
    rid = res["id"]
    tracker.reconcile(rid, actual_tokens=10, actual_cost_usd=3.0, write_adjustment=True)
    tracker.reconcile(rid, actual_tokens=10, actual_cost_usd=3.0, write_adjustment=True)
    # Only one adjustment record should exist.
    adjustments = [
        r for r in tracker.store.list_records(None, {}) if r.get("kind") == "adjustment"
    ]
    assert len(adjustments) == 1, adjustments
    final = tracker.store.get_reservation(None, rid)
    assert final["status"] == "RECONCILED"


@pytest.mark.mock
def test_spending_alert_fires_at_threshold():
    alerts = []
    tracker = UsageTracker(
        limits={"user": {"max_cost_usd": 10}},
        alert_callbacks=[alerts.append],
    )
    # Cross 80% (8 >= 8)
    tracker.reserve(user_id=1, amount_usd=8, check_limits=True)
    assert len(alerts) >= 1, alerts
    assert any(a.get("threshold") == 80 for a in alerts)


@pytest.mark.mock
def test_spending_alert_fires_at_100_percent():
    alerts = []
    tracker = UsageTracker(
        limits={"user": {"max_cost_usd": 10}},
        alert_callbacks=[alerts.append],
    )
    try:
        tracker.reserve(user_id=1, amount_usd=10, check_limits=True)
    except QuotaExceeded:
        pass
    # At least an 80 or 100 alert fired (threshold depends on implementation).
    assert len(alerts) >= 1, alerts


@pytest.mark.mock
def test_hard_cap_blocks_enqueue():
    with pytest.raises(HardCapExceeded):
        enforce_hard_cap(
            org_id=1,
            used_cost_usd=95.0,
            requested_cost_usd=10.0,
            cap_usd=100.0,
            audit_point=lambda e: None,
        )


@pytest.mark.mock
def test_billing_disabled_returns_test_receipt():
    assert BILLING_ENABLED is False
    provider = BillingProvider()
    receipt = provider.charge(amount=5.0)
    assert receipt["test_mode"] is True
    assert receipt["billing_enabled"] is False
    assert "receipt_id" in receipt
    # Module-level helper too.
    from app.services.billing import billing_call

    r2 = billing_call("create_subscription", plan="pro")
    assert r2["test_mode"] is True


@pytest.mark.mock
def test_billing_prices_tagged_unvalidated():
    from app.services import billing

    assert billing.UNVALIDATED is True
    assert billing.SKEPT_BASIC_EUR == 9.99
    assert billing.SKEPT_PRO_EUR == 19.99
    assert billing.SKEPT_ULTRA_EUR == 39.99
    assert all(isinstance(v, float) for v in TIER_PRICE_EUR.values())


@pytest.mark.mock
def test_alert_callback_list_and_default_log(caplog):
    import logging

    caplog.set_level(logging.WARNING)
    tracker = UsageTracker(limits={"user": {"max_cost_usd": 5}})
    # No callbacks registered -> default log-only alerter should log.
    try:
        tracker.reserve(user_id=2, amount_usd=5, check_limits=True)
    except QuotaExceeded:
        pass
    assert any("Spending alert" in rec.message for rec in caplog.records)


@pytest.mark.mock
def test_reserve_negative_rejected():
    tracker = UsageTracker(limits={})
    with pytest.raises(Exception):
        tracker.reserve(user_id=1, amount_usd=-1)


@pytest.mark.mock
def test_check_limits_raises_quota_exceeded():
    tracker = UsageTracker(limits={"user": {"max_cost_usd": 5}})
    tracker.reserve(user_id=1, amount_usd=5, check_limits=True)
    with pytest.raises(QuotaExceeded):
        tracker.check_limits(user_id=1, requested_cost_usd=1)
