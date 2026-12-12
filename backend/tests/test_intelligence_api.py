import pytest
from datetime import datetime, timezone

from app.core.security import hash_password
from app.models import (
    AuditLog,
    BenchmarkResult,
    BenchmarkRun,
    Entitlement,
    Execution,
    ExecutionMode,
    Model,
    ModelCapability,
    ModelPricing,
    OptimizationProfile,
    Organization,
    OrganizationMember,
    Provider,
    RoutingDecision,
    RoutingPolicy,
    Tier,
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
            allowed_modes=["SINGLE", "AUTO"],
            limits={},
        )
    )
    db_session.commit()
    return org, user


def _login(client, email):
    resp = client.post("/auth/login", json={"email": email, "password": "pass"})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.mock
def test_intelligence_admin_only(client, db_session):
    _make_org_user(db_session, "regular@test.com", False, "Regular Org")
    token = _login(client, "regular@test.com")
    headers = {"Authorization": f"Bearer {token}"}
    paths = [
        "/intelligence/models",
        "/intelligence/decisions",
        "/intelligence/rankings",
        "/intelligence/policies",
        "/intelligence/discovery",
        "/intelligence/summary",
    ]
    for path in paths:
        r = client.get(path, headers=headers)
        assert r.status_code in (401, 403), (path, r.status_code, r.text)
    # lifecycle POST
    r = client.post("/intelligence/models/1/lifecycle", json={"status": "active"}, headers=headers)
    assert r.status_code in (401, 403)
    # policy update
    r = client.put("/intelligence/policies/1", json={"weights": {"quality": 0.5}}, headers=headers)
    assert r.status_code in (401, 403)


@pytest.mark.mock
def test_models_list_shape_and_nulls(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    provider = Provider(name="P1", kind="openai-compatible", organization_id=org.id, is_enabled=True, is_healthy=True)
    db_session.add(provider)
    db_session.flush()
    model = Model(
        provider_id=provider.id,
        organization_id=org.id,
        name="m1",
        display_name="Model One",
        is_enabled=True,
        is_verified=False,
        context_window=None,
        max_output_tokens=None,
        extra=None,
    )
    db_session.add(model)
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/models", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data, list)
    item = next(x for x in data if x["id"] == model.id)
    for key in ["id", "name", "provider", "status", "enabled", "verified", "capabilities", "context_window", "max_output", "pricing", "benchmark", "stats"]:
        assert key in item
    assert item["context_window"] is None
    assert item["max_output"] is None
    assert item["benchmark"] is None
    assert item["capabilities"] == []
    assert item["pricing"]["in"] is None
    assert item["pricing"]["out"] is None
    assert item["pricing"]["cached"] is None
    assert item["stats"]["n"] == 0
    assert item["stats"]["success_rate"] is None
    assert item["stats"]["p50_ms"] is None


@pytest.mark.mock
def test_models_list_with_pricing_caps(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    provider = Provider(name="P2", kind="openai-compatible", organization_id=org.id, is_enabled=True, is_healthy=True)
    db_session.add(provider)
    db_session.flush()
    model = Model(
        provider_id=provider.id,
        organization_id=org.id,
        name="m2",
        display_name="Model Two",
        is_enabled=True,
        is_verified=True,
        context_window=8192,
        max_output_tokens=2048,
        extra={"stats": {"n": 5, "success_rate": 0.8, "p50_ms": 100.0, "p95_ms": 200.0, "avg_cost": 0.01, "cost_per_success": 0.012, "confidence": 0.9, "last_at": "2026-01-01T00:00:00Z"}, "benchmark": {"coding": 0.85}},
    )
    db_session.add(model)
    db_session.flush()
    db_session.add(ModelCapability(model_id=model.id, capability="coding"))
    db_session.add(ModelPricing(model_id=model.id, input_cost_per_1m=1.0, output_cost_per_1m=2.0, cached_cost_per_1m=0.5, currency="USD"))
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/models", headers=headers)
    assert r.status_code == 200
    item = next(x for x in r.json() if x["id"] == model.id)
    assert item["capabilities"] == ["coding"]
    assert item["pricing"]["in"] == 1.0
    assert item["pricing"]["out"] == 2.0
    assert item["pricing"]["cached"] == 0.5
    assert item["benchmark"] == {"coding": 0.85}
    assert item["stats"]["n"] == 5
    assert item["stats"]["success_rate"] == 0.8


@pytest.mark.mock
def test_decisions_list(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    rd = RoutingDecision(
        execution_id=None,
        mode=ExecutionMode.SINGLE,
        profile=OptimizationProfile.BALANCED,
        rationale='{"strategy":"SINGLE","receipt":{"strategy":"SINGLE"}}',
        estimated_cost=1.25,
        candidates=[{"model_id": 1, "score": 0.9}],
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(rd)
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/decisions?limit=10", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert isinstance(data, list)
    item = next(x for x in data if x.get("rationale", "").startswith("{"))
    assert item["mode"] == "SINGLE"
    assert item["profile"] == "BALANCED"
    assert item["strategy"] == "SINGLE"
    assert item["estimated_cost"] == 1.25
    assert "execution_id" in item
    assert "created_at" in item


@pytest.mark.mock
def test_decisions_filter_execution_id(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    ex1 = Execution(organization_id=org.id, mode=ExecutionMode.SINGLE, profile=OptimizationProfile.BALANCED, status="COMPLETED")
    ex2 = Execution(organization_id=org.id, mode=ExecutionMode.SINGLE, profile=OptimizationProfile.BALANCED, status="COMPLETED")
    db_session.add_all([ex1, ex2])
    db_session.flush()
    rd1 = RoutingDecision(execution_id=ex1.id, mode=ExecutionMode.SINGLE, profile=OptimizationProfile.BALANCED, rationale="r1", created_at=datetime.now(timezone.utc))
    rd2 = RoutingDecision(execution_id=ex2.id, mode=ExecutionMode.SINGLE, profile=OptimizationProfile.BALANCED, rationale="r2", created_at=datetime.now(timezone.utc))
    db_session.add_all([rd1, rd2])
    db_session.commit()
    # store ids for filter
    eid = ex1.id

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get(f"/intelligence/decisions?execution_id={ex1.id}", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert all(x["execution_id"] == ex1.id for x in data)


@pytest.mark.mock
def test_rankings_honesty_501(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/rankings?domain=coding&policy=BALANCED", headers=headers)
    assert r.status_code in (200, 501), r.text
    if r.status_code == 501:
        assert r.json().get("detail") == "ranking module unavailable"
    else:
        assert isinstance(r.json(), list)


@pytest.mark.mock
def test_policies_list_and_update(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    p = RoutingPolicy(
        organization_id=org.id,
        name="balanced",
        profile=OptimizationProfile.BALANCED,
        weights={"quality": 0.5, "version": 1},
        thresholds={"min_score": 0.3},
        is_default=True,
        is_active=True,
    )
    db_session.add(p)
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/policies", headers=headers)
    assert r.status_code == 200
    assert any(x["id"] == p.id for x in r.json())

    before = db_session.query(AuditLog).count()
    r2 = client.put(
        f"/intelligence/policies/{p.id}",
        json={"weights": {"quality": 0.8}, "thresholds": {"min_score": 0.5}},
        headers=headers,
    )
    assert r2.status_code == 200, r2.text
    data = r2.json()
    assert data["version"] == 2
    assert data["weights"]["quality"] == 0.8
    assert data["thresholds"]["min_score"] == 0.5
    after = db_session.query(AuditLog).count()
    assert after > before


@pytest.mark.mock
def test_policy_update_invalid_weight_key(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    p = RoutingPolicy(
        organization_id=org.id,
        name="p2",
        profile=OptimizationProfile.BALANCED,
        weights={"quality": 0.5, "version": 1},
        thresholds={},
        is_default=False,
        is_active=True,
    )
    db_session.add(p)
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.put(
        f"/intelligence/policies/{p.id}",
        json={"weights": {"foo": 0.1}},
        headers=headers,
    )
    assert r.status_code == 400


@pytest.mark.mock
def test_lifecycle_invalid_status(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    provider = Provider(name="P3", kind="openai-compatible", organization_id=org.id, is_enabled=True, is_healthy=True)
    db_session.add(provider)
    db_session.flush()
    model = Model(provider_id=provider.id, organization_id=org.id, name="m3", is_enabled=True, is_verified=False)
    db_session.add(model)
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.post(f"/intelligence/models/{model.id}/lifecycle", json={"status": "bogus"}, headers=headers)
    assert r.status_code == 400, r.text

    r2 = client.post(f"/intelligence/models/{model.id}/lifecycle", json={"status": "deprecated"}, headers=headers)
    assert r2.status_code == 200, r2.text
    assert r2.json()["lifecycle_status"] == "deprecated"


@pytest.mark.mock
def test_discovery_filter(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    provider = Provider(name="P4", kind="openai-compatible", organization_id=org.id, is_enabled=True, is_healthy=True)
    db_session.add(provider)
    db_session.flush()
    m_disc = Model(provider_id=provider.id, organization_id=org.id, name="disc", is_enabled=True, is_verified=False, extra={"lifecycle_status": "discovered"})
    m_verified = Model(provider_id=provider.id, organization_id=org.id, name="ver", is_enabled=True, is_verified=True, extra={"status": "active"})
    db_session.add_all([m_disc, m_verified])
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/discovery", headers=headers)
    assert r.status_code == 200
    ids = [x["id"] for x in r.json()]
    assert m_disc.id in ids
    assert m_verified.id not in ids


@pytest.mark.mock
def test_summary_math(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    # providers
    p1 = Provider(name="PH", kind="openai-compatible", organization_id=org.id, is_enabled=True, is_healthy=True)
    p2 = Provider(name="PU", kind="openai-compatible", organization_id=org.id, is_enabled=True, is_healthy=False)
    db_session.add_all([p1, p2])
    db_session.flush()
    model = Model(provider_id=p1.id, organization_id=org.id, name="ms", is_enabled=True, is_verified=True)
    db_session.add(model)
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/summary", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["models_total"] >= 1
    assert data["providers_healthy"] >= 1
    assert data["providers_total"] >= 2
    assert "models_by_status" in data
    assert "benchmark_samples" in data
    assert "decisions_last_7d" in data


@pytest.mark.mock
def test_no_secrets_in_payloads(client, db_session, admin_token):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    provider = Provider(name="P5", kind="openai-compatible", organization_id=org.id, is_enabled=True, is_healthy=True)
    db_session.add(provider)
    db_session.flush()
    model = Model(provider_id=provider.id, organization_id=org.id, name="secretmodel", is_enabled=True, is_verified=False, extra={"api_key": "sk-secret", "stats": {}})
    db_session.add(model)
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/models", headers=headers)
    assert r.status_code == 200
    assert "sk-secret" not in r.text


@pytest.mark.mock
def test_tenant_safe_models(client, db_session):
    org_a, user_a = _make_org_user(db_session, "admina@test.com", True, "Org A")
    org_b, user_b = _make_org_user(db_session, "adminb@test.com", True, "Org B")

    # provider + model in org B
    provider_b = Provider(name="PB", kind="openai-compatible", organization_id=org_b.id, is_enabled=True, is_healthy=True)
    db_session.add(provider_b)
    db_session.flush()
    model_b = Model(provider_id=provider_b.id, organization_id=org_b.id, name="mb", is_enabled=True, is_verified=False)
    db_session.add(model_b)
    db_session.commit()

    token_a = _login(client, "admina@test.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    r = client.get("/intelligence/models", headers=headers_a)
    assert r.status_code == 200
    ids = [x["id"] for x in r.json()]
    assert model_b.id not in ids

    token_b = _login(client, "adminb@test.com")
    headers_b = {"Authorization": f"Bearer {token_b}"}
    r2 = client.get("/intelligence/models", headers=headers_b)
    assert r2.status_code == 200
    ids2 = [x["id"] for x in r2.json()]
    assert model_b.id in ids2


@pytest.mark.mock
def test_summary_decisions_last_7d(client, db_session, admin_token):
    rd = RoutingDecision(
        execution_id=None,
        mode=ExecutionMode.SINGLE,
        profile=OptimizationProfile.BALANCED,
        rationale="recent",
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(rd)
    db_session.commit()

    headers = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/intelligence/summary", headers=headers)
    assert r.status_code == 200
    assert r.json()["decisions_last_7d"] >= 1
