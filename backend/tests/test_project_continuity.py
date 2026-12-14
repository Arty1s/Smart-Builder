"""Persistent multi-file continuity tests (Beam)."""

from __future__ import annotations

import hashlib
import io
import os
import types

import pytest

from tests.conftest import auth_headers
from app.core.security import hash_password
from app.db import SessionLocal
from app.models import Organization, OrganizationMember, Project, User
from app.services import project_files as pf
from app.workers.runner import ExecutionWorker, WorkerConfig


def _make_user(db_session, email, slug):
    org = Organization(name="Org %s" % slug, slug=slug, is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(
        email=email,
        hashed_password=hash_password("pass"),
        is_active=True,
        is_admin=False,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    db_session.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
    db_session.commit()
    db_session.refresh(user)
    db_session.refresh(org)
    return user, org


def _login(client, email):
    r = client.post("/auth/login", json={"email": email, "password": "pass"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer %s" % r.json()["access_token"]}


def _project(db_session, org, owner, **kw):
    p = Project(
        organization_id=org.id,
        user_id=owner.id,
        name=kw.get("name", "P"),
        description=kw.get("description"),
    )
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


def _create_project(client, token):
    r = client.post("/projects", json={"name": "P"}, headers=auth_headers(token))
    assert r.status_code in (200, 201), r.text
    return int(r.json()["id"])


def _create_exec(client, token, project_id=None, **extra):
    payload = {"prompt": "Analyze requirements and produce deliverable.", "mode": "SINGLE", "profile": "BALANCED"}
    if project_id is not None:
        payload["project_id"] = project_id
    payload.update(extra)
    r = client.post("/executions", json=payload, headers=auth_headers(token))
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


@pytest.mark.mock
def test_upload_creates_v1(client, db_session):
    u, org = _make_user(db_session, "cv1@t.com", "cv1-org")
    h = _login(client, "cv1@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"hello"
    files = {"file": ("note.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    assert up.status_code == 201
    fid = up.json()["id"]
    assert up.json().get("version") == 1
    assert pf.current_version(db_session, fid) == 1
    vs = client.get(f"/projects/{p.id}/files/{fid}/versions", headers=h)
    assert vs.status_code == 200
    assert [v["version"] for v in vs.json()] == [1]


@pytest.mark.mock
def test_put_content_bumps_v2(client, db_session):
    u, org = _make_user(db_session, "cv2@t.com", "cv2-org")
    h = _login(client, "cv2@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"v1 bytes"
    files = {"file": ("note.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    fid = up.json()["id"]

    new_data = b"v2 bytes changed"
    files2 = {"file": ("note.txt", io.BytesIO(new_data), "text/plain")}
    r = client.put(f"/projects/{p.id}/files/{fid}/content", files=files2, data={"expected_version": 1}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2
    assert pf.current_version(db_session, fid) == 2

    dl = client.get(f"/projects/{p.id}/files/{fid}/download", headers=h)
    assert dl.content == new_data

    # hash recorded
    vs = client.get(f"/projects/{p.id}/files/{fid}/versions", headers=h).json()
    assert vs[-1]["sha256"] == hashlib.sha256(new_data).hexdigest()


@pytest.mark.mock
def test_stale_expected_version_409(client, db_session):
    u, org = _make_user(db_session, "cv3@t.com", "cv3-org")
    h = _login(client, "cv3@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"v1"
    files = {"file": ("note.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    fid = up.json()["id"]

    files2 = {"file": ("note.txt", io.BytesIO(b"v2"), "text/plain")}
    r2 = client.put(f"/projects/{p.id}/files/{fid}/content", files=files2, data={"expected_version": 1}, headers=h)
    assert r2.status_code == 200

    # stale
    files3 = {"file": ("note.txt", io.BytesIO(b"v3"), "text/plain")}
    r3 = client.put(f"/projects/{p.id}/files/{fid}/content", files=files3, data={"expected_version": 1}, headers=h)
    assert r3.status_code == 409
    assert r3.json()["detail"]["current_version"] == 2


@pytest.mark.mock
def test_rollback_restores_old_bytes_as_v3(client, db_session):
    u, org = _make_user(db_session, "cv4@t.com", "cv4-org")
    h = _login(client, "cv4@t.com")
    p = _project(db_session, org, u, name="P")
    original = b"original bytes"
    files = {"file": ("note.txt", io.BytesIO(original), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    fid = up.json()["id"]

    files2 = {"file": ("note.txt", io.BytesIO(b"changed bytes"), "text/plain")}
    client.put(f"/projects/{p.id}/files/{fid}/content", files=files2, data={"expected_version": 1}, headers=h)

    r = client.post(f"/projects/{p.id}/files/{fid}/rollback", json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 3
    assert pf.current_version(db_session, fid) == 3

    dl = client.get(f"/projects/{p.id}/files/{fid}/download", headers=h)
    assert dl.content == original

    # note recorded
    vs = client.get(f"/projects/{p.id}/files/{fid}/versions", headers=h).json()
    assert vs[-1]["note"] == "rollback_of:1"


@pytest.mark.mock
def test_rename_creates_no_version(client, db_session):
    u, org = _make_user(db_session, "cv5@t.com", "cv5-org")
    h = _login(client, "cv5@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"content"
    files = {"file": ("a.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    fid = up.json()["id"]
    before = pf.current_version(db_session, fid)

    mv = client.patch(f"/projects/{p.id}/files/{fid}", json={"name": "a2.txt", "folder": "archive"}, headers=h)
    assert mv.status_code == 200
    after = pf.current_version(db_session, fid)
    assert after == before


@pytest.mark.mock
def test_versions_list_order(client, db_session):
    u, org = _make_user(db_session, "cv6@t.com", "cv6-org")
    h = _login(client, "cv6@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"v1"
    files = {"file": ("n.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    fid = up.json()["id"]
    client.put(f"/projects/{p.id}/files/{fid}/content", files={"file": ("n.txt", io.BytesIO(b"v2"), "text/plain")}, data={"expected_version": 1}, headers=h)
    client.post(f"/projects/{p.id}/files/{fid}/rollback", json={"version": 1}, headers=h)

    vs = client.get(f"/projects/{p.id}/files/{fid}/versions", headers=h).json()
    assert [v["version"] for v in vs] == [1, 2, 3]


@pytest.mark.mock
def test_cross_tenant_versions_404(client, db_session):
    ua, orga = _make_user(db_session, "cva@t.com", "cva-org")
    ub, orgb = _make_user(db_session, "cvb@t.com", "cvb-org")
    ha = _login(client, "cva@t.com")
    hb = _login(client, "cvb@t.com")
    pa = _project(db_session, orga, ua, name="PA")
    data = b"secret"
    files = {"file": ("s.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{pa.id}/files", files=files, headers=ha)
    fid = up.json()["id"]

    assert client.get(f"/projects/{pa.id}/files/{fid}/versions", headers=hb).status_code == 404


@pytest.mark.mock
def test_cross_tenant_rollback_404(client, db_session):
    ua, orga = _make_user(db_session, "cvr@t.com", "cvr-org")
    ub, orgb = _make_user(db_session, "cvrb@t.com", "cvrb-org")
    ha = _login(client, "cvr@t.com")
    hb = _login(client, "cvrb@t.com")
    pa = _project(db_session, orga, ua, name="PA")
    data = b"secret"
    files = {"file": ("s.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{pa.id}/files", files=files, headers=ha)
    fid = up.json()["id"]

    assert client.post(f"/projects/{pa.id}/files/{fid}/rollback", json={"version": 1}, headers=hb).status_code == 404


@pytest.mark.mock
def test_rollback_unknown_version_404(client, db_session):
    u, org = _make_user(db_session, "cvu@t.com", "cvu-org")
    h = _login(client, "cvu@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"x"
    files = {"file": ("s.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    fid = up.json()["id"]
    r = client.post(f"/projects/{p.id}/files/{fid}/rollback", json={"version": 999}, headers=h)
    assert r.status_code == 404


@pytest.mark.mock
def test_runner_sync_completed_writes_both_files(client, db_session, admin_token):
    pid = _create_project(client, admin_token)
    eid = _create_exec(
        client,
        admin_token,
        project_id=pid,
        metadata={"output_files": ["out/result.md"]},
    )
    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="cont-worker", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    assert worker.run_by_id(eid) is True
    db_session.expire_all()

    files = client.get(f"/projects/{pid}/files", headers=auth_headers(admin_token)).json()
    by_key = {(f["folder"], f["name"]): f for f in files}
    assert ("out", "result.md") in by_key
    assert (None, "deliverable.md") in by_key

    r_id = by_key[("out", "result.md")]["id"]
    d_id = by_key[(None, "deliverable.md")]["id"]
    assert pf.current_version(db_session, r_id) == 1
    assert pf.current_version(db_session, d_id) == 1


@pytest.mark.mock
def test_runner_sync_failed_leaves_files(client, db_session, admin_token):
    pid = _create_project(client, admin_token)
    data = b"pre-existing"
    files = {"file": ("a.md", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{pid}/files", files=files, data={"folder": "out"}, headers=auth_headers(admin_token))
    assert up.status_code == 201
    fid = up.json()["id"]
    before_hash = hashlib.sha256(data).hexdigest()
    before_version = pf.current_version(db_session, fid)

    eid = _create_exec(
        client,
        admin_token,
        project_id=pid,
        metadata={"output_files": ["out/a.md"]},
    )

    worker = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="cont-worker-fail", provider_timeout_s=1.0, max_duration_s=5.0),
    )

    async def _fail(*a, **k):
        return {"status": "FAILED", "outputs": {"t1": "should not sync"}, "artifacts": {}, "total_cost_usd": 0.0}

    worker.orchestrator.dispatch = _fail
    assert worker.run_by_id(eid) is True
    db_session.expire_all()

    dl = client.get(f"/projects/{pid}/files/{fid}/download", headers=auth_headers(admin_token))
    assert hashlib.sha256(dl.content).hexdigest() == before_hash
    assert pf.current_version(db_session, fid) == before_version


@pytest.mark.mock
def test_runner_sync_incremental(client, db_session, admin_token):
    pid = _create_project(client, admin_token)
    eid1 = _create_exec(
        client,
        admin_token,
        project_id=pid,
        metadata={"output_files": ["out/a.md"]},
    )
    worker1 = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="cont-inc-1", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    assert worker1.run_by_id(eid1) is True
    db_session.expire_all()

    files = client.get(f"/projects/{pid}/files", headers=auth_headers(admin_token)).json()
    by_key = {(f["folder"], f["name"]): f for f in files}
    a_id = by_key[("out", "a.md")]["id"]
    a_dl_before = client.get(f"/projects/{pid}/files/{a_id}/download", headers=auth_headers(admin_token)).content
    a_hash_before = hashlib.sha256(a_dl_before).hexdigest()

    # second execution adds b.md, leaves a.md untouched
    eid2 = _create_exec(
        client,
        admin_token,
        project_id=pid,
        prompt="Different prompt to change output.",
        metadata={"output_files": ["out/b.md"]},
    )
    worker2 = ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(worker_id="cont-inc-2", provider_timeout_s=1.0, max_duration_s=5.0),
    )
    assert worker2.run_by_id(eid2) is True
    db_session.expire_all()

    files2 = client.get(f"/projects/{pid}/files", headers=auth_headers(admin_token)).json()
    by_key2 = {(f["folder"], f["name"]): f for f in files2}
    assert by_key2[("out", "a.md")]["id"] == a_id

    # a unchanged
    a_dl_after = client.get(f"/projects/{pid}/files/{a_id}/download", headers=auth_headers(admin_token)).content
    assert hashlib.sha256(a_dl_after).hexdigest() == a_hash_before
    assert pf.current_version(db_session, a_id) == 1

    # b created
    assert ("out", "b.md") in by_key2