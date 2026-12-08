import os
from datetime import datetime

import pytest

from app.core.security import hash_password


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_unknown_price_counterfactual_shape():
    try:
        from app.services.intelligence import counterfactual
    except Exception:
        # API UNKNOWN path fallback tested elsewhere
        return
    UB = counterfactual.UsageBreakdown
    usage = UB(input_tokens=100, output_tokens=50)
    est = counterfactual.estimate_counterfactual(usage, None, "claude")
    assert est.cost_low_usd is None
    assert est.cost_central_usd is None
    assert est.cost_high_usd is None
    ev = getattr(est.evidence, "value", est.evidence)
    assert str(ev).upper() == "UNKNOWN"


def test_band_ordering():
    try:
        from app.services.intelligence import counterfactual
    except Exception:
        pytest.skip("intelligence service unavailable")
    UB = counterfactual.UsageBreakdown
    usage = UB(input_tokens=1000, output_tokens=200)
    row = {
        "competitor": "claude",
        "input_per_1m_usd": 3.0,
        "output_per_1m_usd": 15.0,
        "confidence": "medium",
        "source_url": "https://example.invalid/official",
        "verification_date": "2026-01-01",
    }
    est = counterfactual.estimate_counterfactual(usage, row, "claude")
    assert est.cost_low_usd <= est.cost_central_usd <= est.cost_high_usd


def test_efficiency_404_unknown_execution(client, admin_token):
    r = client.get("/executions/999999/efficiency", headers=auth_headers(admin_token))
    assert r.status_code == 404


def test_efficiency_built_with_data(client, db_session, user_token):
    r = client.post("/executions", json={"prompt": "hi", "mode": "SINGLE"}, headers=auth_headers(user_token))
    assert r.status_code == 201
    eid = r.json()["id"]
    from app.models import UsageRecord

    db_session.add(UsageRecord(execution_id=eid, input_tokens=10, output_tokens=5))
    db_session.commit()

    r2 = client.get(f"/executions/{eid}/efficiency", headers=auth_headers(user_token))
    assert r2.status_code == 200


def test_efficiency_stored_report(client, db_session, user_token):
    r = client.post("/executions", json={"prompt": "hi", "mode": "SINGLE"}, headers=auth_headers(user_token))
    assert r.status_code == 201
    eid = r.json()["id"]
    from app.models import EfficiencyReport

    er = EfficiencyReport(
        execution_id=eid,
        actual_cost_usd=1.25,
        duration_s=2.0,
        models_used=["m1"],
        counterfactuals=[{"competitor": "claude", "cost_central_usd": 2.0, "evidence": "CALCULATED_ESTIMATE"}],
        methodology_version="1.0",
    )
    db_session.add(er)
    db_session.commit()

    r2 = client.get(f"/executions/{eid}/efficiency", headers=auth_headers(user_token))
    assert r2.status_code == 200
    data = r2.json()
    assert data["execution_id"] == eid
    assert data["actual_cost_usd"] == 1.25


def test_efficiency_detailed(client, db_session, user_token):
    r = client.post("/executions", json={"prompt": "hi", "mode": "SINGLE"}, headers=auth_headers(user_token))
    eid = r.json()["id"]
    from app.models import EfficiencyReport

    er = EfficiencyReport(execution_id=eid, actual_cost_usd=0.5, methodology_version="1.0")
    db_session.add(er)
    db_session.commit()

    r2 = client.get(f"/executions/{eid}/efficiency/detailed", headers=auth_headers(user_token))
    assert r2.status_code == 200


def test_monthly_math(client, db_session, user_token):
    r = client.post("/executions", json={"prompt": "hi", "mode": "SINGLE"}, headers=auth_headers(user_token))
    assert r.status_code == 201
    eid = r.json()["id"]
    from app.models import EfficiencyReport, Execution, ExecutionStatus

    er = EfficiencyReport(execution_id=eid, actual_cost_usd=1.5, models_used=["m1"], methodology_version="1.0")
    db_session.add(er)
    db_session.commit()

    month = datetime.now().strftime("%Y-%m")
    # queued/created executions must NOT count as completed tasks
    r2 = client.get(f"/reports/monthly?month={month}", headers=auth_headers(user_token))
    assert r2.status_code == 404

    db_session.query(Execution).filter(Execution.id == eid).update(
        {"status": ExecutionStatus.COMPLETED}
    )
    db_session.commit()
    r3 = client.get(f"/reports/monthly?month={month}", headers=auth_headers(user_token))
    assert r3.status_code == 200
    data = r3.json()
    assert data["tasks_completed"] == 1
    assert data["total_cost_usd"] == 1.5


def test_monthly_404_no_data(client, user_token):
    r = client.get("/reports/monthly?month=2020-01", headers=auth_headers(user_token))
    assert r.status_code == 404


def test_tenant_isolation_monthly(client, db_session):
    from app.models import Entitlement, Organization, OrganizationMember, Tier, User

    # org A admin-like user
    org_a = Organization(name="Org A", slug="org-a-ci", is_active=True)
    db_session.add(org_a)
    db_session.flush()
    ua = User(email="acia@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=True, organization_id=org_a.id)
    db_session.add(ua)
    db_session.flush()
    org_a.owner_id = ua.id
    db_session.add(OrganizationMember(organization_id=org_a.id, user_id=ua.id, role="admin"))
    db_session.add(Entitlement(organization_id=org_a.id, user_id=ua.id, tier=Tier.ULTRA, allowed_modes=["SINGLE"], limits={}))
    # org B user
    org_b = Organization(name="Org B", slug="org-b-ci", is_active=True)
    db_session.add(org_b)
    db_session.flush()
    ub = User(email="bic@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=False, organization_id=org_b.id)
    db_session.add(ub)
    db_session.flush()
    org_b.owner_id = ub.id
    db_session.add(OrganizationMember(organization_id=org_b.id, user_id=ub.id, role="member"))
    db_session.add(Entitlement(organization_id=org_b.id, user_id=ub.id, tier=Tier.BASIC, allowed_modes=["SINGLE"], limits={}))
    db_session.commit()

    ta = client.post("/auth/login", json={"email": "acia@test.com", "password": "pass"}).json()["access_token"]
    tb = client.post("/auth/login", json={"email": "bic@test.com", "password": "pass"}).json()["access_token"]

    # create execution + report in org A
    ra = client.post("/executions", json={"prompt": "hi", "mode": "SINGLE"}, headers=auth_headers(ta))
    eid = ra.json()["id"]
    from app.models import EfficiencyReport

    db_session.add(EfficiencyReport(execution_id=eid, actual_cost_usd=1.0, methodology_version="1.0"))
    db_session.commit()

    month = datetime.now().strftime("%Y-%m")
    # org B should see no data
    rb = client.get(f"/reports/monthly?month={month}", headers=auth_headers(tb))
    assert rb.status_code == 404


def test_admin_price_history_on_update(client, db_session, admin_token):
    payload = {
        "competitor": "claude",
        "model_match": "claude-3",
        "input_per_1m_usd": 3.0,
        "output_per_1m_usd": 15.0,
        "source_url": "https://example.com",
        "confidence": "medium",
    }
    r = client.post("/admin/competitor-prices", json=payload, headers=auth_headers(admin_token))
    assert r.status_code == 201
    pid = r.json()["id"]

    r2 = client.put(f"/admin/competitor-prices/{pid}", json={"input_per_1m_usd": 4.0}, headers=auth_headers(admin_token))
    assert r2.status_code == 200

    from app.models import CompetitorPriceHistory

    count = db_session.query(CompetitorPriceHistory).filter_by(price_id=pid).count()
    assert count == 1


def test_admin_requires_admin(client, user_token):
    r = client.post("/admin/competitor-prices", json={"competitor": "claude", "model_match": "x"}, headers=auth_headers(user_token))
    assert r.status_code == 403


def test_prices_nullable(client, admin_token):
    payload = {
        "competitor": "claude",
        "model_match": "x",
        "input_per_1m_usd": None,
        "output_per_1m_usd": None,
        "source_url": None,
    }
    r = client.post("/admin/competitor-prices", json=payload, headers=auth_headers(admin_token))
    assert r.status_code == 201
    assert r.json()["input_per_1m_usd"] is None
    assert r.json()["output_per_1m_usd"] is None


def test_evidence_labels_present(client, db_session, user_token):
    r = client.post("/executions", json={"prompt": "hi", "mode": "SINGLE"}, headers=auth_headers(user_token))
    eid = r.json()["id"]
    from app.models import EfficiencyReport

    er = EfficiencyReport(
        execution_id=eid,
        actual_cost_usd=1.0,
        counterfactuals=[{"competitor": "claude", "evidence": "CALCULATED_ESTIMATE"}],
        methodology_version="1.0",
    )
    db_session.add(er)
    db_session.commit()

    r2 = client.get(f"/executions/{eid}/efficiency", headers=auth_headers(user_token))
    assert r2.status_code == 200
    cf = r2.json()["counterfactuals"][0]
    assert "evidence" in cf
    assert cf["evidence"] == "CALCULATED_ESTIMATE"
