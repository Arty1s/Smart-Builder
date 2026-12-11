"""Tests for storage and tracing (Beam)."""
from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
import sys

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _set_storage_path(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    # ensure no S3
    for k in ("S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_ENDPOINT_URL"):
        monkeypatch.delenv(k, raising=False)


# --- storage ----------------------------------------------------------------
def test_local_roundtrip_tenant_prefix(tmp_path, monkeypatch):
    _set_storage_path(tmp_path, monkeypatch)
    from app.services.storage import get_storage, LocalStorage

    s = get_storage()
    assert isinstance(s, LocalStorage)
    key = "org-1/artifacts/123"
    meta = s.put(key, b"hello", "text/plain")
    assert meta["key"] == key
    assert s.get(key) == b"hello"
    # tenant prefix on disk
    assert (tmp_path / "storage" / "objects" / "org-1" / "artifacts" / "123").exists()
    s.delete(key)
    with pytest.raises(FileNotFoundError):
        s.get(key)


def test_traversal_rejected(tmp_path, monkeypatch):
    _set_storage_path(tmp_path, monkeypatch)
    from app.services.storage import get_storage, validate_key

    s = get_storage()
    for bad in ("../etc/passwd", "org-1/../x", "/abs", "org-1//x", "org-1/./x"):
        with pytest.raises(ValueError):
            validate_key(bad)
        with pytest.raises(ValueError):
            s.put(bad, b"x")
    # get/delete too
    with pytest.raises(ValueError):
        s.get("../nope")


def test_integrity_mismatch_detected(tmp_path, monkeypatch):
    _set_storage_path(tmp_path, monkeypatch)
    from app.services.storage import get_storage

    s = get_storage()
    key = "org-2/artifacts/9"
    s.put(key, b"original", "text/plain")
    # tamper
    p = tmp_path / "storage" / "objects" / "org-2" / "artifacts" / "9"
    p.write_bytes(b"tampered")
    with pytest.raises(ValueError):
        s.get(key)


def test_factory_local_without_s3(tmp_path, monkeypatch):
    _set_storage_path(tmp_path, monkeypatch)
    from app.services.storage import get_storage, LocalStorage

    assert isinstance(get_storage(), LocalStorage)


def test_max_size_enforced(tmp_path, monkeypatch):
    _set_storage_path(tmp_path, monkeypatch)
    from app.services.storage import get_storage, MAX_OBJECT_BYTES

    s = get_storage()
    big = b"x" * (MAX_OBJECT_BYTES + 1)
    with pytest.raises(ValueError):
        s.put("org-1/k", big)


def test_storage_health(tmp_path, monkeypatch):
    _set_storage_path(tmp_path, monkeypatch)
    from app.services.storage import get_storage

    h = get_storage().health()
    assert "backend" in h
    assert "ok" in h
    assert "detail" in h
    assert h["ok"] is True


# --- tracing ----------------------------------------------------------------
def test_span_records_duration_and_status():
    from app.core import tracing

    tracing.clear()
    with tracing.span("db", "q", table="users"):
        pass
    snaps = tracing.snapshot()
    assert len(snaps) == 1
    t = snaps[0]
    assert t.name == "q"
    assert t.kind == "db"
    assert t.status == "ok"
    assert isinstance(t.duration_ms, (int, float))
    assert t.duration_ms >= 0


def test_span_error_status():
    from app.core import tracing

    tracing.clear()
    try:
        with tracing.span("x", "y"):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    t = tracing.snapshot()[-1]
    assert t.status == "error"


def test_redaction_removes_secret_attrs():
    from app.core import tracing

    tracing.clear()
    with tracing.span("p", "chat", api_key="secret", token="tok", safe="ok"):
        pass
    t = tracing.snapshot()[-1]
    assert "api_key" not in t.attrs
    assert "token" not in t.attrs
    assert t.attrs.get("safe") == "ok"
    # to_dict redacted too
    d = t.to_dict()
    assert "api_key" not in d["attrs"]


def test_snapshot_bounded():
    from app.core import tracing

    tracing.clear()
    for i in range(2100):
        with tracing.span("k", f"s{i}"):
            pass
    snaps = tracing.snapshot()
    assert len(snaps) <= 2000
    assert len(snaps) == 2000


def test_traced_chat_attrs():
    from app.core import tracing

    tracing.clear()
    with tracing.traced_chat(model="m1", provider="prov") as s:
        s.attrs["tokens"] = 5
        s.attrs["cost_usd"] = 0.1
    t = tracing.snapshot()[-1]
    assert t.attrs.get("model") == "m1"
    assert t.attrs.get("provider") == "prov"
    assert t.attrs.get("tokens") == 5


def test_thread_safety_basic():
    from app.core import tracing

    tracing.clear()
    def worker():
        for i in range(50):
            with tracing.span("t", "n"):
                pass

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    # 8*50 = 400 spans (bounded by 2000)
    assert len(tracing.snapshot()) == 400


# --- ops endpoints -----------------------------------------------------------
def test_ops_endpoints_shapes():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.ops import router

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    r = c.get("/metrics")
    assert r.status_code == 200
    data = r.json()
    assert "storage" in data
    assert "traces_count" in data
    r2 = c.get("/metrics/traces?limit=10")
    assert r2.status_code == 200
    d2 = r2.json()
    assert "traces" in d2
    assert isinstance(d2["traces"], list)
    r3 = c.get("/metrics/providers")
    assert r3.status_code == 200
    assert "providers" in r3.json()


# --- artifacts delegation -----------------------------------------------------
def test_large_artifact_delegated_function_level(tmp_path, monkeypatch):
    _set_storage_path(tmp_path, monkeypatch)
    from app.models import Artifact
    from app.api.artifacts import ensure_storage_backed

    art = Artifact(id=42, name="big", content_type="text/plain", extra={"content": "x" * 200000})
    ensure_storage_backed(art, db=None, org_id=7)
    assert art.extra.get("storage_key") == "org-7/artifacts/42"
    from app.services.storage import get_storage

    data = get_storage().get("org-7/artifacts/42")
    assert len(data) == 200000


def test_signed_url_contains_token(client, admin_token, db_session):
    # create execution + artifact
    from app.models import Execution, Artifact, ExecutionStatus

    ex = Execution(prompt="t", status=ExecutionStatus.CREATED, organization_id=1)
    db_session.add(ex)
    db_session.flush()
    art = Artifact(execution_id=ex.id, name="a", content_type="text/plain", extra={"storage_key": "org-1/artifacts/99"})
    db_session.add(art)
    db_session.commit()
    db_session.refresh(art)

    r = client.get(f"/artifacts/{art.id}/url", headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200, r.text
    data = r.json()
    url = data.get("url") or data.get("signed_url")
    assert "token=" in url