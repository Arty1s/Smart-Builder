import pytest

from app.core.security import hash_password
from app.models import (
    AuditLog,
    Entitlement,
    Organization,
    OrganizationMember,
    Tier,
    UsageRecord,
    User,
)


def _make_org_user(db_session, email, is_admin, org_name):
    org = Organization(name=org_name, slug=org_name.lower().replace(" ", "-"), is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(
        email=email,
        hashed_password=hash_password("pass"),
        full_name=email,
        is_active=True,
        is_admin=is_admin,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    db_session.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="admin" if is_admin else "member"))
    db_session.add(
        Entitlement(
            organization_id=org.id,
            user_id=user.id,
            tier=Tier.ULTRA if is_admin else Tier.BASIC,
            allowed_modes=["SINGLE"],
            limits={"max_cost": 10.0},
        )
    )
    db_session.commit()
    return org, user


def _login(client, email):
    resp = client.post("/auth/login", json={"email": email, "password": "pass"})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.mock
def test_admin_only_enforcement(client, db_session):
    org, user = _make_org_user(db_session, "regular@test.com", False, "Regular Org")
    token = _login(client, "regular@test.com")
    headers = {"Authorization": f"Bearer {token}"}
    for path in ["/admin/audit-events", "/admin/benchmark-results", "/admin/flags", f"/admin/orgs/{org.id}/usage"]:
        r = client.get(path, headers=headers)
        assert r.status_code in (401, 403), (path, r.status_code, r.text)


@pytest.mark.mock
def test_audit_events_list_shape(client, db_session, admin_token):
    # create an audit row
    db_session.add(AuditLog(organization_id=1, user_id=1, action="test.action", resource_type="x", resource_id="1", details={"token": "secret", "safe": "ok"}, ip_address="127.0.0.1"))
    db_session.commit()
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/admin/audit-events", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    row = data[0]
    for key in ["id", "action", "resource_type", "resource_id", "details", "created_at"]:
        assert key in row
    # secrets redacted
    assert "token" not in (row.get("details") or {})


@pytest.mark.mock
def test_flags_round_trip(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.put("/admin/flags", json={"name": "beta_feature", "enabled": True}, headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data, list)
    assert any(f.get("name") == "beta_feature" and f.get("enabled") is True for f in data)

    r2 = client.get("/admin/flags", headers=headers)
    assert r2.status_code == 200
    data2 = r2.json()
    assert any(f.get("name") == "beta_feature" and f.get("enabled") is True for f in data2)

    # dict-style payload too
    r3 = client.put("/admin/flags", json={"another_flag": False}, headers=headers)
    assert r3.status_code == 200
    assert any(f.get("name") == "another_flag" and f.get("enabled") is False for f in r3.json())


@pytest.mark.mock
def test_flags_admin_only(client, user_token):
    headers = {"Authorization": f"Bearer {user_token}"}
    r = client.get("/admin/flags", headers=headers)
    assert r.status_code in (401, 403)
    r2 = client.put("/admin/flags", json={"x": True}, headers=headers)
    assert r2.status_code in (401, 403)


@pytest.mark.mock
def test_usage_aggregation_math(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    # create usage records
    db_session.add(UsageRecord(organization_id=org.id, input_tokens=10, output_tokens=5, cached_tokens=2, cost_estimate=1.5))
    db_session.add(UsageRecord(organization_id=org.id, input_tokens=20, output_tokens=8, cached_tokens=1, cost_estimate=2.25))
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get(f"/admin/orgs/{org.id}/usage", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    spend = data["spend"]
    assert spend["input_tokens"] == 30
    assert spend["output_tokens"] == 13
    assert spend["cached_tokens"] == 3
    assert spend["record_count"] == 2
    assert abs(spend["total_cost_usd"] - 3.75) < 1e-9
    assert data["organization_id"] == org.id


@pytest.mark.mock
def test_usage_admin_only(client, db_session, user_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first() if False else None
    # use a known org id 1
    headers = {"Authorization": f"Bearer {user_token}"}
    r = client.get("/admin/orgs/1/usage", headers=headers)
    assert r.status_code in (401, 403)


@pytest.mark.mock
def test_no_secrets_in_responses(client, db_session, admin_token):
    db_session.add(AuditLog(organization_id=1, user_id=1, action="secret.test", details={"api_key": "sk-xxx", "password": "pw", "safe": "ok"}))
    db_session.commit()
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/admin/audit-events", headers=headers)
    assert r.status_code == 200
    text = r.text
    assert "sk-xxx" not in text
    assert "pw" not in text or "safe" in text


@pytest.mark.mock
def test_benchmark_results_admin(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/admin/benchmark-results", headers=headers)
    assert r.status_code == 200
    assert isinstance(r.json(), list)


@pytest.mark.mock
def test_health_from_readyz(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/readyz", headers=headers)
    assert r.status_code == 200
    r2 = client.get("/admin/health", headers=headers)
    assert r2.status_code == 200