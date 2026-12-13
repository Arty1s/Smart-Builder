import io
import os

import pytest

from tests.conftest import auth_headers
from app.core.security import hash_password
from app.models import Organization, OrganizationMember, Project, User
from app.services import retrieval as R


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


@pytest.mark.mock
def test_upload_list_download_roundtrip(client, db_session):
    u, org = _make_user(db_session, "pf1@t.com", "pf1-org")
    h = _login(client, "pf1@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"hello project file bytes"
    files = {"file": ("note.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, data={"folder": "docs"}, headers=h)
    assert up.status_code == 201, up.text
    fid = up.json()["id"]
    assert up.json()["memory_ingested"] is True

    lst = client.get(f"/projects/{p.id}/files", params={"folder": "docs"}, headers=h)
    assert lst.status_code == 200
    assert any(f["id"] == fid for f in lst.json())

    dl = client.get(f"/projects/{p.id}/files/{fid}/download", headers=h)
    assert dl.status_code == 200
    assert dl.content == data
    assert "attachment" in dl.headers.get("content-disposition", "")


@pytest.mark.mock
def test_tenant_isolation_404(client, db_session):
    ua, orga = _make_user(db_session, "pfa@t.com", "pfa-org")
    ub, orgb = _make_user(db_session, "pfb@t.com", "pfb-org")
    ha = _login(client, "pfa@t.com")
    hb = _login(client, "pfb@t.com")
    pa = _project(db_session, orga, ua, name="PA")
    data = b"secret"
    files = {"file": ("s.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{pa.id}/files", files=files, headers=ha)
    assert up.status_code == 201
    fid = up.json()["id"]

    assert client.get(f"/projects/{pa.id}/files", headers=hb).status_code == 404
    assert client.get(f"/projects/{pa.id}/files/{fid}/download", headers=hb).status_code == 404
    assert client.delete(f"/projects/{pa.id}/files/{fid}", headers=hb).status_code == 404


@pytest.mark.mock
def test_traversal_rejected_400(client, db_session):
    u, org = _make_user(db_session, "pft@t.com", "pft-org")
    h = _login(client, "pft@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"x"
    # bad folder
    files = {"file": ("a.txt", io.BytesIO(data), "text/plain")}
    r = client.post(f"/projects/{p.id}/files", files=files, data={"folder": "../evil"}, headers=h)
    assert r.status_code == 400, r.text
    # bad name
    files = {"file": ("../evil.txt", io.BytesIO(data), "text/plain")}
    r2 = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    assert r2.status_code == 400, r2.text


@pytest.mark.mock
def test_oversize_413(client, db_session, monkeypatch):
    monkeypatch.setenv("PROJECT_FILE_MAX_BYTES", "10")
    u, org = _make_user(db_session, "pfo@t.com", "pfo-org")
    h = _login(client, "pfo@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"x" * 20
    files = {"file": ("big.txt", io.BytesIO(data), "text/plain")}
    r = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    assert r.status_code == 413, r.text


@pytest.mark.mock
def test_bad_extension_415(client, db_session):
    u, org = _make_user(db_session, "pfbx@t.com", "pfbx-org")
    h = _login(client, "pfbx@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"\x00\x01\x02"
    files = {"file": ("bad.exe", io.BytesIO(data), "application/octet-stream")}
    r = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    assert r.status_code == 415, r.text


@pytest.mark.mock
def test_rename_move_and_collision_409(client, db_session):
    u, org = _make_user(db_session, "pfr@t.com", "pfr-org")
    h = _login(client, "pfr@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"content"
    files = {"file": ("a.txt", io.BytesIO(data), "text/plain")}
    up1 = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    assert up1.status_code == 201
    fid1 = up1.json()["id"]
    files = {"file": ("b.txt", io.BytesIO(data), "text/plain")}
    up2 = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    assert up2.status_code == 201

    # move fid1 to folder and rename
    mv = client.patch(f"/projects/{p.id}/files/{fid1}", json={"name": "a2.txt", "folder": "archive"}, headers=h)
    assert mv.status_code == 200, mv.text
    assert mv.json()["folder"] == "archive"
    assert mv.json()["name"] == "a2.txt"

    # collision: rename b.txt to a2.txt in archive? create collision by moving second file
    # First move second to archive with same name should 409
    coll = client.patch(f"/projects/{p.id}/files/{up2.json()['id']}", json={"name": "a2.txt", "folder": "archive"}, headers=h)
    assert coll.status_code == 409, coll.text


@pytest.mark.mock
def test_delete_removes_and_download_404(client, db_session):
    u, org = _make_user(db_session, "pfd@t.com", "pfd-org")
    h = _login(client, "pfd@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"to delete"
    files = {"file": ("d.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    fid = up.json()["id"]
    dl_before = client.get(f"/projects/{p.id}/files/{fid}/download", headers=h)
    assert dl_before.status_code == 200

    d = client.delete(f"/projects/{p.id}/files/{fid}", headers=h)
    assert d.status_code == 200, d.text

    dl_after = client.get(f"/projects/{p.id}/files/{fid}/download", headers=h)
    assert dl_after.status_code == 404


@pytest.mark.mock
def test_unauthenticated_401(client, db_session):
    u, org = _make_user(db_session, "pfu@t.com", "pfu-org")
    p = _project(db_session, org, u, name="P")
    r = client.get(f"/projects/{p.id}/files")
    assert r.status_code == 401
    r2 = client.post(f"/projects/{p.id}/files")
    assert r2.status_code == 401


@pytest.mark.mock
def test_text_upload_creates_memory_document(client, db_session):
    u, org = _make_user(db_session, "pfm@t.com", "pfm-org")
    h = _login(client, "pfm@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"quantum banana telescope notes for memory"
    files = {"file": ("notes.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    assert up.status_code == 201, up.text
    assert up.json()["memory_ingested"] is True

    # query memory documents
    docs = db_session.query(R.MemoryDocument).filter(R.MemoryDocument.project_id == p.id).all()
    assert len(docs) >= 1
    assert any(d.name == "notes.txt" for d in docs)


@pytest.mark.mock
def test_folder_filtering(client, db_session):
    u, org = _make_user(db_session, "pff@t.com", "pff-org")
    h = _login(client, "pff@t.com")
    p = _project(db_session, org, u, name="P")
    for folder in ["a", "b"]:
        data = b"content " + folder.encode()
        files = {"file": (f"f{folder}.txt", io.BytesIO(data), "text/plain")}
        client.post(f"/projects/{p.id}/files", files=files, data={"folder": folder}, headers=h)

    ra = client.get(f"/projects/{p.id}/files", params={"folder": "a"}, headers=h)
    assert ra.status_code == 200
    assert all(f["folder"] == "a" for f in ra.json())
    assert len(ra.json()) == 1

    rb = client.get(f"/projects/{p.id}/files", params={"folder": "b"}, headers=h)
    assert rb.status_code == 200
    assert len(rb.json()) == 1

    rall = client.get(f"/projects/{p.id}/files", headers=h)
    assert len(rall.json()) == 2


@pytest.mark.mock
def test_delete_storage_missing_note(client, db_session):
    # simulate missing storage object by deleting from storage manually
    u, org = _make_user(db_session, "pfmiss@t.com", "pfmiss-org")
    h = _login(client, "pfmiss@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"missing storage"
    files = {"file": ("m.txt", io.BytesIO(data), "text/plain")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    fid = up.json()["id"]
    sk = up.json()["storage_key"]
    from app.services.storage import get_storage
    get_storage().delete(sk)
    d = client.delete(f"/projects/{p.id}/files/{fid}", headers=h)
    assert d.status_code == 200
    assert d.json().get("note") == "storage object missing"


@pytest.mark.mock
def test_binary_upload_not_ingested(client, db_session):
    u, org = _make_user(db_session, "pfbn@t.com", "pfbn-org")
    h = _login(client, "pfbn@t.com")
    p = _project(db_session, org, u, name="P")
    data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
    files = {"file": ("img.png", io.BytesIO(data), "image/png")}
    up = client.post(f"/projects/{p.id}/files", files=files, headers=h)
    assert up.status_code == 201, up.text
    assert up.json()["memory_ingested"] is False
    docs = db_session.query(R.MemoryDocument).filter(R.MemoryDocument.project_id == p.id).all()
    assert len(docs) == 0