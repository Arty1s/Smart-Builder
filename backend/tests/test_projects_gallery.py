import io

import pytest

from tests.conftest import auth_headers


def _admin_headers(admin_token):
    return auth_headers(admin_token)


def test_type_validation_rejects_bad_value(client, admin_token):
    h = _admin_headers(admin_token)
    r = client.post("/projects", json={"name": "p", "type": "bogus"}, headers=h)
    assert r.status_code == 400


def test_favorite_archive_roundtrip(client, admin_token):
    h = _admin_headers(admin_token)
    r = client.post("/projects", json={"name": "p"}, headers=h)
    assert r.status_code == 201
    pid = r.json()["id"]
    r2 = client.patch(f"/projects/{pid}", json={"is_favorite": True, "is_archived": True}, headers=h)
    assert r2.status_code == 200
    data = r2.json()
    assert data["is_favorite"] is True
    assert data["is_archived"] is True
    r3 = client.get(f"/projects/{pid}", headers=h)
    assert r3.json()["is_favorite"] is True
    assert r3.json()["is_archived"] is True


def test_duplicate_copies_fields_not_conversations(client, admin_token, db_session):
    from app.models import Conversation

    h = _admin_headers(admin_token)
    r = client.post(
        "/projects",
        json={"name": "p", "instructions": "do x", "type": "research", "icon": "folder"},
        headers=h,
    )
    assert r.status_code == 201
    pid = r.json()["id"]
    # attach a conversation to original project
    org_id = r.json()["organization_id"]
    user_id = r.json()["user_id"]
    conv = Conversation(project_id=pid, organization_id=org_id, user_id=user_id, title="c")
    db_session.add(conv)
    db_session.commit()

    r2 = client.post(f"/projects/{pid}/duplicate", headers=h)
    assert r2.status_code == 201
    new = r2.json()
    assert new["name"] == "p copy"
    assert new["instructions"] == "do x"
    assert new["type"] == "research"
    assert new["icon"] == "folder"
    # conversations not copied
    count = db_session.query(Conversation).filter(Conversation.project_id == new["id"]).count()
    assert count == 0


def test_thumbnail_404_when_none(client, admin_token):
    h = _admin_headers(admin_token)
    r = client.post("/projects", json={"name": "p"}, headers=h)
    pid = r.json()["id"]
    r2 = client.get(f"/projects/{pid}/thumbnail", headers=h)
    assert r2.status_code == 404
    assert r2.json()["detail"] == "no thumbnail"


def test_thumbnail_upload_and_serve_roundtrip(client, admin_token):
    h = _admin_headers(admin_token)
    r = client.post("/projects", json={"name": "p"}, headers=h)
    pid = r.json()["id"]
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    files = {"file": ("t.png", io.BytesIO(png), "image/png")}
    up = client.post(f"/projects/{pid}/thumbnail", files=files, headers=h)
    assert up.status_code == 201
    assert up.json()["artifact_id"] is not None
    srv = client.get(f"/projects/{pid}/thumbnail", headers=h)
    assert srv.status_code == 200
    assert srv.content == png
    assert srv.headers["content-type"].startswith("image/png")


def test_preview_404_when_none(client, admin_token):
    h = _admin_headers(admin_token)
    r = client.post("/projects", json={"name": "p"}, headers=h)
    pid = r.json()["id"]
    r2 = client.get(f"/projects/{pid}/preview", headers=h)
    assert r2.status_code == 404


def test_refresh_renderer_unavailable(client, admin_token):
    h = _admin_headers(admin_token)
    r = client.post("/projects", json={"name": "p"}, headers=h)
    pid = r.json()["id"]
    r2 = client.post(f"/projects/{pid}/thumbnail/refresh", headers=h)
    assert r2.status_code == 200
    assert r2.json()["status"] == "renderer_unavailable"


def test_tenant_isolation_thumbnail_404(client, db_session):
    from app.core.security import hash_password
    from app.models import Entitlement, Organization, OrganizationMember, Tier, User

    # org A
    org_a = Organization(name="Org A", slug="org-a2", is_active=True)
    db_session.add(org_a)
    db_session.flush()
    ua = User(email="a2@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=False, organization_id=org_a.id)
    db_session.add(ua)
    db_session.flush()
    org_a.owner_id = ua.id
    db_session.add(OrganizationMember(organization_id=org_a.id, user_id=ua.id, role="member"))
    db_session.add(Entitlement(organization_id=org_a.id, user_id=ua.id, tier=Tier.BASIC, allowed_modes=["SINGLE"], limits={}))
    # org B
    org_b = Organization(name="Org B", slug="org-b2", is_active=True)
    db_session.add(org_b)
    db_session.flush()
    ub = User(email="b2@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=True, organization_id=org_b.id)
    db_session.add(ub)
    db_session.flush()
    org_b.owner_id = ub.id
    db_session.add(OrganizationMember(organization_id=org_b.id, user_id=ub.id, role="admin"))
    db_session.add(Entitlement(organization_id=org_b.id, user_id=ub.id, tier=Tier.ULTRA, allowed_modes=["SINGLE"], limits={}))
    db_session.commit()

    ta = client.post("/auth/login", json={"email": "a2@test.com", "password": "pass"}).json()["access_token"]
    tb = client.post("/auth/login", json={"email": "b2@test.com", "password": "pass"}).json()["access_token"]
    ha = {"Authorization": f"Bearer {ta}"}
    hb = {"Authorization": f"Bearer {tb}"}

    # B creates project
    r = client.post("/projects", json={"name": "B project"}, headers=hb)
    assert r.status_code == 201
    pid = r.json()["id"]
    # A cannot see thumbnail (project not found -> 404)
    r2 = client.get(f"/projects/{pid}/thumbnail", headers=ha)
    assert r2.status_code == 404


def test_icon_validation_max_length(client, admin_token):
    h = _admin_headers(admin_token)
    long_icon = "a" * 65
    r = client.post("/projects", json={"name": "p", "icon": long_icon}, headers=h)
    assert r.status_code == 400