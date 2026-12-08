import pytest


@pytest.mark.mock
def test_tenant_isolation_projects(client, db_session):
    from app.core.security import hash_password
    from app.models import Entitlement, Organization, OrganizationMember, Tier, User

    # org A user
    org_a = Organization(name="Org A", slug="org-a", is_active=True)
    db_session.add(org_a)
    db_session.flush()
    ua = User(email="a@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=False, organization_id=org_a.id)
    db_session.add(ua)
    db_session.flush()
    org_a.owner_id = ua.id
    db_session.add(OrganizationMember(organization_id=org_a.id, user_id=ua.id, role="member"))
    db_session.add(Entitlement(organization_id=org_a.id, user_id=ua.id, tier=Tier.BASIC, allowed_modes=["SINGLE"], limits={}))
    # org B user
    org_b = Organization(name="Org B", slug="org-b", is_active=True)
    db_session.add(org_b)
    db_session.flush()
    ub = User(email="b@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=False, organization_id=org_b.id)
    db_session.add(ub)
    db_session.flush()
    org_b.owner_id = ub.id
    db_session.add(OrganizationMember(organization_id=org_b.id, user_id=ub.id, role="member"))
    db_session.add(Entitlement(organization_id=org_b.id, user_id=ub.id, tier=Tier.BASIC, allowed_modes=["SINGLE"], limits={}))
    db_session.commit()

    # login both
    ta = client.post("/auth/login", json={"email": "a@test.com", "password": "pass"}).json()["access_token"]
    tb = client.post("/auth/login", json={"email": "b@test.com", "password": "pass"}).json()["access_token"]

    ha = {"Authorization": f"Bearer {ta}"}
    hb = {"Authorization": f"Bearer {tb}"}

    # A creates project
    r = client.post("/projects", json={"name": "A project"}, headers=ha)
    assert r.status_code == 201

    # B cannot see A's project
    lb = client.get("/projects", headers=hb)
    assert lb.status_code == 200
    assert all(p["name"] != "A project" for p in lb.json())
    # B list empty
    assert lb.json() == [] or all("A project" not in p["name"] for p in lb.json())
