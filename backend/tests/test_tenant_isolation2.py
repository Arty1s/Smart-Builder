import pytest

from app.core.security import hash_password
from app.models import (
    Artifact,
    EfficiencyReport,
    Entitlement,
    Organization,
    OrganizationMember,
    Tier,
    User,
)


def _setup_two_orgs(db_session):
    org_a = Organization(name="Org A2", slug="org-a2", is_active=True)
    db_session.add(org_a)
    db_session.flush()
    org_b = Organization(name="Org B2", slug="org-b2", is_active=True)
    db_session.add(org_b)
    db_session.flush()

    alice = User(email="alice2@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=True, organization_id=org_a.id)
    amy = User(email="amy2@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=False, organization_id=org_a.id)
    bob = User(email="bob2@test.com", hashed_password=hash_password("pass"), is_active=True, is_admin=False, organization_id=org_b.id)
    db_session.add_all([alice, amy, bob])
    db_session.flush()

    for u, role in ((alice, "admin"), (amy, "member")):
        db_session.add(OrganizationMember(organization_id=org_a.id, user_id=u.id, role=role))
    db_session.add(OrganizationMember(organization_id=org_b.id, user_id=bob.id, role="member"))

    for u, org in ((alice, org_a), (amy, org_a), (bob, org_b)):
        db_session.add(Entitlement(organization_id=org.id, user_id=u.id, tier=Tier.BASIC, allowed_modes=["SINGLE"], limits={}))

    db_session.commit()
    return org_a, org_b, alice, amy, bob


def _login(client, email):
    r = client.post("/auth/login", json={"email": email, "password": "pass"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.mock
def test_tenant_isolation2_cross_org_and_spoofing(client, db_session):
    org_a, org_b, alice, amy, bob = _setup_two_orgs(db_session)

    ta = _login(client, "alice2@test.com")
    ty = _login(client, "amy2@test.com")
    tb = _login(client, "bob2@test.com")
    ha, hy, hb = _headers(ta), _headers(ty), _headers(tb)

    # Create resources in org A as alice.
    r_proj = client.post("/projects", json={"name": "A project 2"}, headers=ha)
    assert r_proj.status_code == 201, r_proj.text
    project_id = r_proj.json()["id"]

    r_conv = client.post("/conversations", json={"title": "A conv 2", "project_id": project_id}, headers=ha)
    assert r_conv.status_code == 201, r_conv.text
    conv_id = r_conv.json()["id"]

    r_msg = client.post(f"/conversations/{conv_id}/messages", json={"role": "user", "content": "hello"}, headers=ha)
    assert r_msg.status_code == 201, r_msg.text

    r_prov = client.post(
        "/providers",
        json={"name": "A provider 2", "kind": "mock", "is_mock": True, "is_enabled": True, "is_healthy": True},
        headers=ha,
    )
    assert r_prov.status_code == 201, r_prov.text
    provider_id = r_prov.json()["id"]

    r_exec = client.post(
        "/executions",
        json={"prompt": "hi", "mode": "SINGLE", "profile": "BALANCED", "project_id": project_id},
        headers=ha,
    )
    assert r_exec.status_code == 201, r_exec.text
    exec_id = r_exec.json()["id"]

    # Stored efficiency report for the execution (so GET returns 200 for allowed users).
    db_session.add(EfficiencyReport(execution_id=exec_id, actual_cost_usd=1.0, methodology_version="1.0"))
    # Artifact linked to the execution.
    art = Artifact(execution_id=exec_id, name="a.txt", kind="file", uri="C:/tmp/a.txt", size_bytes=4)
    db_session.add(art)
    db_session.commit()
    artifact_id = art.id

    # Workspace for project (file-ish resource).
    r_ws = client.post(f"/projects/{project_id}/workspaces", json={"name": "ws"}, headers=ha)
    assert r_ws.status_code == 201, r_ws.text

    # --- Spoofing: alice creates with org B's org_id -> 403 ---
    r_spoof = client.post("/projects", json={"name": "spoof", "organization_id": org_b.id}, headers=ha)
    assert r_spoof.status_code == 403, r_spoof.text

    # --- Bob (org B) must NOT access org A resources ---
    assert client.get(f"/projects/{project_id}", headers=hb).status_code == 404
    assert client.get(f"/conversations/{conv_id}/messages", headers=hb).status_code == 404
    assert client.get(f"/executions/{exec_id}", headers=hb).status_code == 404
    assert client.post(f"/executions/{exec_id}/cancel", headers=hb).status_code == 404
    assert client.get(f"/executions/{exec_id}/events", headers=hb).status_code == 404
    assert client.get(f"/providers/{provider_id}", headers=hb).status_code == 404
    assert client.get(f"/executions/{exec_id}/efficiency", headers=hb).status_code == 404
    assert client.get(f"/projects/{project_id}/workspaces", headers=hb).status_code == 404

    # Bob's history must not include A's execution.
    r_hist_b = client.get("/executions/history", headers=hb)
    assert r_hist_b.status_code == 200
    assert exec_id not in [e["id"] for e in r_hist_b.json()]

    # Artifact helper-level isolation.
    from app.api._tenant import get_artifact
    from fastapi import HTTPException

    try:
        get_artifact(db_session, artifact_id, bob)
        raised = False
    except HTTPException as e:
        raised = True
        assert e.status_code == 404
    assert raised is True

    # --- Amy (peer in org A) CAN access org A resources ---
    assert client.get(f"/projects/{project_id}", headers=hy).status_code == 200
    r_msgs_amy = client.get(f"/conversations/{conv_id}/messages", headers=hy)
    assert r_msgs_amy.status_code == 200
    assert len(r_msgs_amy.json()) >= 1
    assert client.get(f"/executions/{exec_id}", headers=hy).status_code == 200
    assert client.get(f"/providers/{provider_id}", headers=hy).status_code == 200
    assert client.get(f"/executions/{exec_id}/efficiency", headers=hy).status_code == 200
    r_hist_amy = client.get("/executions/history", headers=hy)
    assert r_hist_amy.status_code == 200
    assert exec_id in [e["id"] for e in r_hist_amy.json()]
