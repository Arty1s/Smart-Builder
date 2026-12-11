import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET", "test-secret-key")
os.environ.setdefault("CREDENTIALS_KEY", "t7XE1fKUhd70eoUdZcDNA-fK9FPbgowRRydwqR_FIPU=")
os.environ.setdefault("ALLOW_DEV_DEFAULTS", "true")
os.environ.setdefault("OPENCODE_BASE_URL", "https://api.opencode.example")
os.environ.setdefault("BILLING_WEBHOOK_SECRET", "test-secret")

import pytest

from app.main import app
from app.api.billing import router as billing_router
from app.api.webhooks import router as webhooks_router

# Wire routers for this test module (coordinator normally wires them).
_existing = {getattr(r, "path", None) for r in app.routes}
if "/billing/plans" not in _existing:
    app.include_router(billing_router)
if "/webhooks/billing" not in _existing:
    app.include_router(webhooks_router)


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def _sign(payload):
    from app.services.billing_provider import sign

    return sign(payload)


# ---------------------------------------------------------------------------
# Plans / provisional
# ---------------------------------------------------------------------------
def test_plans_endpoint_provisional(client, user_token):
    r = client.get("/billing/plans", headers=auth_headers(user_token))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("provisional") is True
    assert isinstance(data.get("plans"), list) and len(data["plans"]) >= 3
    for p in data["plans"]:
        assert p.get("provisional") is True


# ---------------------------------------------------------------------------
# Subscribe
# ---------------------------------------------------------------------------
def test_subscribe_basic_to_pro_grants_modes(client, user_token, db_session):
    r = client.post("/billing/subscribe", json={"plan": "pro"}, headers=auth_headers(user_token))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["receipt"]["test_mode"] is True
    assert data["subscription"]["tier"] == "PRO"
    # entitlements updated
    from app.models import Entitlement

    org_id = None
    # find via user
    from app.models import User

    u = db_session.query(User).filter(User.email == "user@test.com").first()
    org_id = u.organization_id
    ent = db_session.query(Entitlement).filter(Entitlement.organization_id == org_id).first()
    db_session.refresh(ent)
    assert "SAME_MODEL_MULTI" in (ent.allowed_modes or [])


def test_downgrade_allowed_modes_reduced(client, user_token, db_session):
    client.post("/billing/subscribe", json={"plan": "pro"}, headers=auth_headers(user_token))
    r = client.post("/billing/change-plan", json={"plan": "basic"}, headers=auth_headers(user_token))
    assert r.status_code == 200, r.text
    assert r.json()["subscription"]["tier"] == "BASIC"
    from app.models import Entitlement, User

    u = db_session.query(User).filter(User.email == "user@test.com").first()
    ent = db_session.query(Entitlement).filter(Entitlement.organization_id == u.organization_id).first()
    db_session.refresh(ent)
    assert ent.allowed_modes == ["SINGLE"] or set(ent.allowed_modes or []) == {"SINGLE"}


def test_cancel_at_period_end_keeps_access(client, user_token):
    client.post("/billing/subscribe", json={"plan": "pro"}, headers=auth_headers(user_token))
    r = client.post("/billing/cancel", headers=auth_headers(user_token))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["receipt"]["test_mode"] is True
    sub = data["subscription"]
    assert sub["cancel_at_period_end"] is True
    assert sub["access_allowed"] is True
    assert sub["expired"] is False


def test_expired_flag_after_period_end(client, user_token, db_session):
    client.post("/billing/subscribe", json={"plan": "pro"}, headers=auth_headers(user_token))
    client.post("/billing/cancel", headers=auth_headers(user_token))

    # force period end into the past
    from app.models import Subscription, User
    from datetime import datetime, timezone, timedelta

    u = db_session.query(User).filter(User.email == "user@test.com").first()
    sub = db_session.query(Subscription).filter(Subscription.organization_id == u.organization_id).first()
    sub.current_period_end = datetime.now(timezone.utc) - timedelta(days=1)
    sub.ends_at = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.commit()
    r = client.get("/billing/subscription", headers=auth_headers(user_token))
    assert r.status_code == 200
    data = r.json()
    assert data["expired"] is True
    assert data["access_allowed"] is False


def test_reactivate(client, user_token):
    client.post("/billing/subscribe", json={"plan": "pro"}, headers=auth_headers(user_token))
    client.post("/billing/cancel", headers=auth_headers(user_token))
    r = client.post("/billing/reactivate", headers=auth_headers(user_token))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["receipt"]["test_mode"] is True
    assert data["subscription"]["cancel_at_period_end"] is False
    assert data["subscription"]["access_allowed"] is True


# ---------------------------------------------------------------------------
# Invoices
# ---------------------------------------------------------------------------
def test_change_plan_creates_invoice_zero(client, user_token):
    client.post("/billing/subscribe", json={"plan": "pro"}, headers=auth_headers(user_token))
    r = client.post("/billing/change-plan", json={"plan": "ultra"}, headers=auth_headers(user_token))
    assert r.status_code == 200, r.text
    inv = client.get("/billing/invoices", headers=auth_headers(user_token))
    assert inv.status_code == 200
    invoices = inv.json()["invoices"]
    assert len(invoices) >= 1
    assert any(float(i["amount_eur"]) == 0.0 for i in invoices)


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------
def test_webhook_invalid_signature_400(client):
    payload = {"event_id": "evt_bad", "type": "subscription.updated", "organization_id": 1}
    r = client.post("/webhooks/billing", json=payload, headers={"X-Billing-Signature": "deadbeef", "Authorization": "Bearer dummy"})
    assert r.status_code == 400


def test_webhook_valid_applied_once_duplicate(client, user_token, db_session):
    # get org id
    from app.models import User

    u = db_session.query(User).filter(User.email == "user@test.com").first()
    org_id = u.organization_id
    payload = {
        "event_id": "evt_ok_1",
        "type": "subscription.updated",
        "organization_id": org_id,
        "plan": "ultra",
        "status": "active",
    }
    sig = _sign(payload)
    r1 = client.post("/webhooks/billing", json=payload, headers={"X-Billing-Signature": sig, "Authorization": "Bearer dummy"})
    assert r1.status_code == 200, r1.text
    assert r1.json().get("duplicate") is not True
    # subscription updated
    rsub = client.get("/billing/subscription", headers=auth_headers(user_token))
    assert rsub.json()["tier"] == "ULTRA"

    # duplicate
    r2 = client.post("/webhooks/billing", json=payload, headers={"X-Billing-Signature": sig, "Authorization": "Bearer dummy"})
    assert r2.status_code == 200
    assert r2.json().get("duplicate") is True


def test_webhook_payment_failed_marks_status(client, user_token, db_session):
    from app.models import User

    u = db_session.query(User).filter(User.email == "user@test.com").first()
    org_id = u.organization_id
    payload = {
        "event_id": "evt_fail_1",
        "type": "invoice.payment_failed",
        "organization_id": org_id,
    }
    sig = _sign(payload)
    r = client.post("/webhooks/billing", json=payload, headers={"X-Billing-Signature": sig, "Authorization": "Bearer dummy"})
    assert r.status_code == 200, r.text
    sub = client.get("/billing/subscription", headers=auth_headers(user_token)).json()
    assert str(sub["status"]).lower() in ("payment_failed", "past_due")


def test_webhook_canceled(client, user_token, db_session):
    from app.models import User

    u = db_session.query(User).filter(User.email == "user@test.com").first()
    org_id = u.organization_id
    payload = {
        "event_id": "evt_cancel_1",
        "type": "subscription.canceled",
        "organization_id": org_id,
    }
    sig = _sign(payload)
    r = client.post("/webhooks/billing", json=payload, headers={"X-Billing-Signature": sig, "Authorization": "Bearer dummy"})
    assert r.status_code == 200, r.text
    sub = client.get("/billing/subscription", headers=auth_headers(user_token)).json()
    assert str(sub["status"]).lower() == "canceled"


# ---------------------------------------------------------------------------
# Usage summary
# ---------------------------------------------------------------------------
def test_usage_summary_math(client, user_token, db_session):
    from app.models import UsageRecord, User

    u = db_session.query(User).filter(User.email == "user@test.com").first()
    org_id = u.organization_id
    db_session.add(UsageRecord(organization_id=org_id, user_id=u.id, input_tokens=10, output_tokens=5, cached_tokens=2, cost_estimate=1.25))
    db_session.add(UsageRecord(organization_id=org_id, user_id=u.id, input_tokens=3, output_tokens=2, cached_tokens=0, cost_estimate=0.5))
    db_session.commit()

    r = client.get("/billing/usage-summary", headers=auth_headers(user_token))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["tokens"] == 10 + 5 + 2 + 3 + 2
    assert abs(data["estimated_cost"] - 1.75) < 1e-9
    assert data["executions"] == 2


# ---------------------------------------------------------------------------
# Billing disabled / provider
# ---------------------------------------------------------------------------
def test_billing_disabled_receipt_test_mode(client, user_token, monkeypatch):
    # default disabled; subscribe returns test_mode true (already covered but explicit)
    r = client.post("/billing/subscribe", json={"plan": "basic"}, headers=auth_headers(user_token))
    assert r.status_code == 200
    assert r.json()["receipt"]["test_mode"] is True


def test_stripe_provider_raises_clear_error(monkeypatch):
    monkeypatch.setenv("BILLING_PROVIDER", "stripe")
    from app.services.billing_provider import get_billing_provider

    with pytest.raises(NotImplementedError, match="configure Stripe credentials"):
        get_billing_provider()


def test_get_subscription_state_default(client, user_token):
    r = client.get("/billing/subscription", headers=auth_headers(user_token))
    assert r.status_code == 200
    data = r.json()
    assert data["tier"] in ("BASIC", "PRO", "ULTRA")
    assert "test_mode" in data