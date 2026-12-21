from datetime import date, datetime, timedelta, timezone

import pytest

from app.models import (
    Execution,
    ExecutionStatus,
    Model,
    OperatingCost,
    Provider,
    UsageRecord,
    User,
)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _seed_usage(db):
    now = datetime.now(timezone.utc)
    oc = Provider(name="OpenCode", kind="opencode", base_url="https://opencode.ai/zen/v1", is_mock=False)
    other = Provider(name="Other", kind="openai-compatible", is_mock=False)
    mock = Provider(name="Mock", kind="mock", is_mock=True)
    db.add_all([oc, other, mock])
    db.flush()
    m1 = Model(provider_id=oc.id, name="oc-model")
    m2 = Model(provider_id=other.id, name="other-model")
    m3 = Model(provider_id=mock.id, name="mock-model")
    db.add_all([m1, m2, m3])
    db.flush()
    user = db.query(User).filter(User.email == "user@test.com").one()
    e1 = Execution(user_id=user.id, organization_id=user.organization_id, status=ExecutionStatus.COMPLETED, created_at=now)
    e2 = Execution(user_id=user.id, organization_id=user.organization_id, status=ExecutionStatus.FAILED, error="boom", created_at=now)
    db.add_all([e1, e2])
    db.flush()
    db.add_all(
        [
            UsageRecord(user_id=user.id, execution_id=e1.id, provider_id=oc.id, model_id=m1.id,
                        input_tokens=100, output_tokens=50, cost_estimate=0.30, created_at=now),
            UsageRecord(user_id=user.id, execution_id=e1.id, provider_id=other.id, model_id=m2.id,
                        input_tokens=10, output_tokens=5, cost_estimate=0.10, created_at=now),
            UsageRecord(user_id=user.id, execution_id=e2.id, provider_id=mock.id, model_id=m3.id,
                        input_tokens=999, output_tokens=999, cost_estimate=5.0, created_at=now),
            # outside the 30 day range
            UsageRecord(user_id=user.id, provider_id=oc.id, model_id=m1.id, input_tokens=1, output_tokens=1,
                        cost_estimate=9.0, created_at=now - timedelta(days=90)),
        ]
    )
    db.add(
        OperatingCost(name="OpenCode Go", vendor="opencode", category="subscription", amount_usd=10,
                      billing_period="monthly", allowance_usd=60,
                      starts_on=now - timedelta(days=400))
    )
    db.add(
        OperatingCost(name="Old VPS", vendor="hosting", category="infrastructure", amount_usd=8,
                      billing_period="monthly", starts_on=now - timedelta(days=400), ends_on=now - timedelta(days=200))
    )
    db.commit()
    return user


@pytest.mark.mock
def test_non_admin_forbidden(client, user_token):
    for path in ["/admin/analytics/overview", "/admin/analytics/users", "/admin/analytics/costs"]:
        r = client.get(path, headers=_h(user_token))
        assert r.status_code in (401, 403), (path, r.status_code)


@pytest.mark.mock
def test_platform_admin_email_allowlist(client, admin_token, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "PLATFORM_ADMIN_EMAILS", "someone-else@test.com")
    assert client.get("/admin/analytics/overview", headers=_h(admin_token)).status_code == 403
    monkeypatch.setattr(settings, "PLATFORM_ADMIN_EMAILS", "Admin@Test.com, someone-else@test.com")
    assert client.get("/admin/analytics/overview", headers=_h(admin_token)).status_code == 200


@pytest.mark.mock
def test_overview_numbers(client, db_session, admin_token, user_token):
    _seed_usage(db_session)
    r = client.get("/admin/analytics/overview?days=30", headers=_h(admin_token))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["users"]["total"] == 2
    assert d["users"]["admins"] == 1
    assert d["activity"]["executions"] == 2
    assert d["activity"]["failed"] == 1
    assert d["activity"]["success_rate"] == 0.5
    # mock usage and out-of-range usage are excluded
    assert d["usage"]["cost_usd"] == pytest.approx(0.40)
    assert d["usage"]["input_tokens"] == 110
    assert d["opencode"]["configured"] is True
    assert d["opencode"]["metered_cost_usd"] == pytest.approx(0.30)
    assert d["opencode"]["share_of_usage"] == pytest.approx(0.75)
    assert d["opencode"]["plan_monthly_usd"] == 10
    assert d["opencode"]["allowance_monthly_usd"] == 60
    # the ended VPS is not part of the current burn
    assert d["costs"]["monthly_burn_usd"] == 10
    # 30 days of a $10/month plan, prorated
    assert d["costs"]["fixed_in_range_usd"] == pytest.approx(10 * 30 / (365.25 / 12), abs=0.4)
    assert len(d["daily"]) == 30
    assert sum(x["executions"] for x in d["daily"]) == 2
    assert d["top_users"][0]["email"] == "user@test.com"
    assert d["recent_failures"][0]["error"] == "boom"

    with_mock = client.get("/admin/analytics/overview?days=30&include_mock=true", headers=_h(admin_token)).json()
    assert with_mock["usage"]["cost_usd"] == pytest.approx(5.40)


@pytest.mark.mock
def test_users_table(client, db_session, admin_token, user_token):
    _seed_usage(db_session)
    r = client.get("/admin/analytics/users?sort=cost", headers=_h(admin_token))
    assert r.status_code == 200, r.text
    rows = r.json()["users"]
    assert rows[0]["email"] == "user@test.com"
    assert rows[0]["executions"] == 2
    assert rows[0]["failed"] == 1
    assert rows[0]["cost_usd"] == pytest.approx(0.40)
    assert rows[0]["lifetime_cost_usd"] == pytest.approx(9.40)
    assert rows[0]["last_active"] is not None
    s = client.get("/admin/analytics/users?search=ADMIN", headers=_h(admin_token)).json()
    assert [u["email"] for u in s["users"]] == ["admin@test.com"]


@pytest.mark.mock
def test_costs_crud(client, admin_token):
    body = {
        "name": "OpenCode Go",
        "vendor": "opencode",
        "category": "subscription",
        "amount_usd": 10,
        "billing_period": "monthly",
        "allowance_usd": 60,
        "starts_on": date.today().isoformat(),
    }
    r = client.post("/admin/analytics/costs", json=body, headers=_h(admin_token))
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert r.json()["monthly_equivalent_usd"] == 10

    body["billing_period"] = "yearly"
    body["amount_usd"] = 120
    r = client.put(f"/admin/analytics/costs/{cid}", json=body, headers=_h(admin_token))
    assert r.status_code == 200, r.text
    assert r.json()["monthly_equivalent_usd"] == 10

    bad = {**body, "vendor": "nope"}
    assert client.post("/admin/analytics/costs", json=bad, headers=_h(admin_token)).status_code == 422
    bad = {**body, "ends_on": "2000-01-01"}
    assert client.post("/admin/analytics/costs", json=bad, headers=_h(admin_token)).status_code == 422

    assert len(client.get("/admin/analytics/costs", headers=_h(admin_token)).json()) == 1
    assert client.delete(f"/admin/analytics/costs/{cid}", headers=_h(admin_token)).status_code == 204
    assert client.get("/admin/analytics/costs", headers=_h(admin_token)).json() == []
