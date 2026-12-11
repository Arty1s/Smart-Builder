"""API-level tests: generated files are stored, executed, previewed and zipped."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deliverables import PREVIEW_CSP, router
from app.core.deps import get_current_user, get_db
from app.db import SessionLocal
from app.models import Artifact, Organization, OrganizationMember, User
from app.services import deliverables as deliverables_service

SPEC = {
    "business_name": "<img src=x onerror=alert(1)> Store & Co",
    "tagline": "Real files, not descriptions",
    "primary_color": "#123456",
    "contact_email": "sales@example.test",
    "sections": [
        {"id": "products", "title": "Products", "body": "Built by the deliverables service."},
        {"id": "team", "title": "Team", "body": "Contact us for details."},
    ],
}


@pytest.fixture
def api_org_id():
    db = SessionLocal()
    try:
        org = Organization(name="Deliverables Org", slug="deliverables-org", is_active=True)
        db.add(org)
        db.flush()
        # The authenticated principal must exist: executions carry a user FK.
        user = User(
            id=1,
            email="deliverables@example.test",
            hashed_password="unused",
            is_active=True,
            organization_id=org.id,
        )
        db.add(user)
        db.flush()
        db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="admin"))
        db.commit()
        return org.id
    finally:
        db.close()


@pytest.fixture
def api_client(api_org_id):
    app = FastAPI()
    app.include_router(router)
    holder = {"user": SimpleNamespace(id=1, organization_id=api_org_id, is_admin=False)}

    def override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: holder["user"]
    with TestClient(app) as client:
        yield client, holder, api_org_id
    app.dependency_overrides.clear()


def _artifacts(execution_id: int) -> list[Artifact]:
    db = SessionLocal()
    try:
        return (
            db.query(Artifact)
            .filter(Artifact.execution_id == execution_id)
            .order_by(Artifact.id.asc())
            .all()
        )
    finally:
        db.close()


def _index_id(files: list[dict]) -> int:
    return next(item["id"] for item in files if item["name"] == "index.html")


# ---------------------------------------------------------------------------
# Site generation endpoint
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_create_site_stores_real_artifacts_and_validation(api_client, monkeypatch):
    monkeypatch.delenv("CODE_EXEC_ENABLED", raising=False)
    client, _user, org_id = api_client
    response = client.post("/deliverables/site", json={"spec": SPEC})
    assert response.status_code == 200, response.text
    body = response.json()

    names = [entry["name"] for entry in body["files"]]
    assert {
        "index.html",
        "styles.css",
        "app.js",
        "README.md",
        "assets/.gitkeep",
        "tests/test_site.py",
    } <= set(names)
    assert all(entry["bytes"] > 0 and len(entry["sha256"]) == 64 for entry in body["files"])
    assert body["organization_id"] == org_id
    assert body["download_zip_url"] == f"/deliverables/{body['execution_id']}/archive"
    assert any(c["name"] == "title_present" and c["passed"] is True for c in body["validation"]["checks"])

    stored = _artifacts(body["execution_id"])
    assert len(stored) == len(body["files"])
    assert all(art.kind == "file" and art.uri and Path(art.uri).is_file() for art in stored)
    index_art = next(art for art in stored if art.name == "index.html")
    extra = index_art.extra
    assert extra["workspace_path"] == body["workspace_path"]
    assert extra["organization_id"] == org_id
    assert extra["project_id"] is None
    assert "<img src=x" not in extra["content"]
    assert "&lt;img src=x" in extra["content"]
    assert len(extra["content"].encode("utf-8")) <= 200_000


def test_archive_streams_zip_with_stored_content(api_client):
    client, _user, _org = api_client
    created = client.post("/deliverables/site", json={"spec": SPEC}).json()
    response = client.get(created["download_zip_url"])
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/zip")
    assert f"deliverable-{created['execution_id']}.zip" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert "index.html" in names and "tests/test_site.py" in names
        html_bytes = archive.read("index.html")
        assert b"&lt;img src=x" in html_bytes
        assert b"<img src=x" not in html_bytes
        assert len(html_bytes) == next(f["bytes"] for f in created["files"] if f["name"] == "index.html")


def test_preview_headers_and_restricted_csp(api_client):
    client, _user, _org = api_client
    created = client.post("/deliverables/site", json={"spec": SPEC}).json()
    artifact_id = _index_id(created["files"])
    response = client.get(f"/deliverables/site/{artifact_id}/preview")
    assert response.status_code == 200, response.text
    assert response.headers["content-security-policy"] == PREVIEW_CSP
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "style-src 'unsafe-inline'" in response.headers["content-security-policy"]
    assert "img-src data:" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-type"].startswith("text/html")
    assert b"&lt;img src=x" in response.content
    assert b"<img src=x" not in response.content


def test_preview_rejects_non_site_artifact(api_client):
    client, _user, _org = api_client
    created = client.post("/deliverables/report", json={"kind": "business", "spec": SPEC}).json()
    artifact_id = created["files"][0]["id"]
    response = client.get(f"/deliverables/site/{artifact_id}/preview")
    assert response.status_code == 404


def test_tenant_isolation_on_archive_and_preview(api_client):
    client, holder, _org_a = api_client
    created = client.post("/deliverables/site", json={"spec": SPEC}).json()
    artifact_id = _index_id(created["files"])

    db = SessionLocal()
    try:
        other = Organization(name="Other Org", slug="other-org", is_active=True)
        db.add(other)
        db.commit()
        other_id = other.id
    finally:
        db.close()
    # A different principal in another tenant (no membership in org A).
    holder["user"] = SimpleNamespace(id=999, organization_id=other_id, is_admin=False)

    assert client.get(created["download_zip_url"]).status_code == 404
    assert client.get(f"/deliverables/site/{artifact_id}/preview").status_code == 404
    assert client.get(f"/artifacts/{artifact_id}/download").status_code == 404


# ---------------------------------------------------------------------------
# Reports / scopes
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_report_artifacts_and_archive(api_client):
    client, _user, _org = api_client
    response = client.post(
        "/deliverables/report",
        json={"kind": "research", "spec": SPEC},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert {f["name"] for f in body["files"]} == {
        "research_report.md",
        "research_dataset.csv",
        "research_table.md",
    }
    archive = client.get(body["download_zip_url"])
    assert archive.status_code == 200
    with zipfile.ZipFile(io.BytesIO(archive.content)) as zf:
        assert set(zf.namelist()) == {f["name"] for f in body["files"]}
        assert b"Citation placeholder" in zf.read("research_report.md")
        assert b"section_id,title,body" in zf.read("research_dataset.csv")


@pytest.mark.mock
def test_project_scope_archive_and_missing_project(api_client):
    client, _user, org_id = api_client
    db = SessionLocal()
    try:
        from app.models import Project

        # Two projects so the project id differs from the execution id and the
        # project-scope branch of the archive endpoint is genuinely exercised.
        db.add(Project(name="Unrelated Project", organization_id=org_id, type="general"))
        db.flush()
        project = Project(name="Site Project", organization_id=org_id, type="general")
        db.add(project)
        db.commit()
        project_id = project.id
    finally:
        db.close()
    assert project_id != 1

    created = client.post(
        "/deliverables/site", json={"spec": SPEC, "project_id": project_id}
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["project_id"] == project_id
    archived = client.get(f"/deliverables/{project_id}/archive")
    assert archived.status_code == 200, archived.text
    with zipfile.ZipFile(io.BytesIO(archived.content)) as zf:
        assert "index.html" in zf.namelist()

    missing = client.post("/deliverables/site", json={"spec": SPEC, "project_id": 999999})
    assert missing.status_code == 404


def test_archive_reports_missing_content_instead_of_silently_skipping(api_client):
    client, _user, _org = api_client
    created = client.post("/deliverables/site", json={"spec": SPEC}).json()
    db = SessionLocal()
    try:
        art = db.query(Artifact).filter(Artifact.name == "styles.css").first()
        art.extra = {k: v for k, v in art.extra.items() if k not in ("content", "storage_key")}
        db.commit()
    finally:
        db.close()
    response = client.get(created["download_zip_url"])
    assert response.status_code == 409
    assert "styles.css" in response.json()["detail"]


# ---------------------------------------------------------------------------
# Execution honesty
# ---------------------------------------------------------------------------


@pytest.mark.mock
def test_validation_sandbox_run_captured_when_enabled(api_client, monkeypatch):
    calls = []

    def fake_run(cmd, policy, **_):
        calls.append(list(cmd))
        return {
            "ok": True,
            "exit_code": 0,
            "timed_out": False,
            "stdout": "noise\n3 passed in 0.2s\n",
            "stderr": "stderr tail\n",
        }

    monkeypatch.setattr(deliverables_service, "code_exec_flag_enabled", lambda: True)
    monkeypatch.setattr(deliverables_service, "run_sandboxed", fake_run)
    client, _user, _org = api_client
    body = client.post("/deliverables/site", json={"spec": SPEC}).json()
    assert body["validation"]["passed"] is True
    check = next(c for c in body["validation"]["checks"] if c["name"] == "sandbox_pytest")
    assert check["stdout_tail"].endswith("3 passed in 0.2s\n")
    assert check["stderr_tail"] == "stderr tail\n"
    assert "3 passed" in check["evidence"]
    assert calls and "pytest" in calls[0]


@pytest.mark.mock
def test_validation_honest_when_code_execution_disabled(api_client, monkeypatch):
    monkeypatch.setattr(deliverables_service, "code_exec_flag_enabled", lambda: False)
    client, _user, _org = api_client
    body = client.post("/deliverables/site", json={"spec": SPEC}).json()
    validation = body["validation"]
    assert validation["passed"] is None
    assert validation["reason"] == "code execution disabled"
    check = next(c for c in validation["checks"] if c["name"] == "sandbox_pytest")
    assert check["passed"] is None
    assert check["reason"] == "code execution disabled"


def test_real_generated_pytest_suite_executes_in_sandbox(api_client, monkeypatch):
    monkeypatch.setenv("CODE_EXEC_ENABLED", "true")
    client, _user, _org = api_client
    body = client.post("/deliverables/site", json={"spec": SPEC}).json()
    validation = body["validation"]
    assert validation["code_execution_enabled"] is True
    check = next(c for c in validation["checks"] if c["name"] == "sandbox_pytest")
    assert check["passed"] is True, check["evidence"]
    assert "passed" in check["stdout_tail"]
    assert validation["passed"] is True
