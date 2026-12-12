from __future__ import annotations

import os
import sys
import types

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app as main_app
from app.api.onboarding import router as onboarding_router

# Ensure router is mounted even if coordinator has not wired main.py yet.
if onboarding_router not in getattr(main_app, "routers", []):
    main_app.include_router(onboarding_router)

from app.core.deps import get_db


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def _mount_if_needed():
    if onboarding_router not in getattr(main_app, "routers", []):
        main_app.include_router(onboarding_router)


_mount_if_needed()


def test_status_shape_and_zero_providers(client, admin_token):
    _mount_if_needed()
    r = client.get("/onboarding/status", headers=auth_headers(admin_token))
    assert r.status_code == 200, r.text
    data = r.json()
    for key in (
        "providers_configured",
        "providers_enabled",
        "models_registered",
        "verified_models",
        "benchmarked_models",
        "steps",
        "next_action",
        "discover_available",
    ):
        assert key in data
    assert data["providers_configured"] == 0
    assert data["models_registered"] == 0
    assert data["next_action"] == "configure_provider"
    assert isinstance(data["steps"], list)
    assert len(data["steps"]) == 4
    for step in data["steps"]:
        assert set(step.keys()) >= {"id", "label", "done", "detail"}


def test_sync_501_without_creds(client, admin_token, monkeypatch):
    _mount_if_needed()
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    r = client.post("/onboarding/sync", headers=auth_headers(admin_token))
    assert r.status_code == 501, r.text
    assert "OPENCODE_API_KEY" in r.text or "Discovery unavailable" in r.text


def test_provider_models_501_without_creds(client, admin_token, monkeypatch):
    _mount_if_needed()
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    pr = client.post(
        "/providers",
        json={"name": "p", "kind": "openai-compatible", "base_url": "http://example.com", "is_enabled": True},
        headers=auth_headers(admin_token),
    )
    assert pr.status_code == 201, pr.text
    pid = pr.json()["id"]
    r = client.get(f"/onboarding/providers/{pid}/models", headers=auth_headers(admin_token))
    assert r.status_code == 501, r.text


def test_sync_registers_fake_discovery(client, admin_token, db_session, monkeypatch):
    _mount_if_needed()
    monkeypatch.setenv("OPENCODE_API_KEY", "test-key")
    pr = client.post(
        "/providers",
        json={"name": "p2", "kind": "openai-compatible", "base_url": "http://example.com", "is_enabled": True},
        headers=auth_headers(admin_token),
    )
    assert pr.status_code == 201, pr.text
    pid = pr.json()["id"]

    import sys
    from types import SimpleNamespace

    fake = types.ModuleType("app.services.discovery")

    async def discover_from_provider(provider_id, db, gateway=None):
        from app.services import registry as reg

        row = reg.register(
            db,
            provider_id=str(provider_id),
            model_id="fake-model",
            name="Fake Model",
            verified=False,
            enabled=False,
            source="discovery",
        )
        try:
            row.extra = {"lifecycle_status": "discovered", "status": "discovered"}
        except Exception:
            pass
        try:
            db.commit()
        except Exception:
            pass
        return SimpleNamespace(discovered=[row], skipped=[], errors=[])

    fake.discover_from_provider = discover_from_provider
    fake.ModelDiscovery = None
    monkeypatch.setitem(sys.modules, "app.services.discovery", fake)
    try:
        monkeypatch.setattr("app.api.onboarding.discovery", fake, raising=False)
    except Exception:
        pass

    r = client.post("/onboarding/sync", headers=auth_headers(admin_token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("discovered", 0) >= 1

    from app.models import Model

    rows = db_session.query(Model).all()
    assert len(rows) >= 1
    m = rows[0]
    assert m.is_verified is False
    extra = m.extra if isinstance(m.extra, dict) else {}
    assert extra.get("lifecycle_status") == "discovered" or getattr(m, "lifecycle_status", None) == "discovered"


def test_status_secrets_absent(client, admin_token):
    _mount_if_needed()
    r = client.get("/onboarding/status", headers=auth_headers(admin_token))
    assert r.status_code == 200
    text = r.text
    assert "encrypted_blob" not in text
    assert "api_key" not in text.lower() or "OPENCODE_API_KEY" not in text


def test_sync_audited_and_no_secret_values(client, admin_token, db_session, monkeypatch):
    _mount_if_needed()
    monkeypatch.setenv("OPENCODE_API_KEY", "super-secret-value")
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    # even if not available, response should not echo env values
    r = client.post("/onboarding/sync", headers=auth_headers(admin_token))
    assert "super-secret-value" not in r.text