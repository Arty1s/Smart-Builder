"""Ops / observability tests (Beam ops)."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _app_with_router():
    from app.api.ops import router

    app = FastAPI()
    app.include_router(router)
    return app


# --- correlation -----------------------------------------------------------
def test_correlation_propagates_inbound_header():
    from app.core.correlation import setup_correlation

    app = FastAPI()
    setup_correlation(app)

    @app.get("/x")
    def x():
        return {"ok": True}

    c = TestClient(app)
    r = c.get("/x", headers={"X-Request-ID": "abc-123"})
    assert r.status_code == 200
    assert r.headers.get("x-request-id") == "abc-123"


def test_correlation_generates_header_when_missing():
    from app.core.correlation import setup_correlation

    app = FastAPI()
    setup_correlation(app)

    @app.get("/x")
    def x():
        return {"ok": True}

    c = TestClient(app)
    r = c.get("/x")
    assert r.status_code == 200
    rid = r.headers.get("x-request-id")
    assert rid and len(rid) >= 8


def test_correlation_sets_contextvar():
    from app.core.correlation import get_request_id, setup_correlation

    app = FastAPI()
    setup_correlation(app)
    captured = {}

    @app.get("/x")
    def x():
        captured["rid"] = get_request_id()
        return {"ok": True}

    c = TestClient(app)
    r = c.get("/x", headers={"X-Request-ID": "ctx-42"})
    assert r.status_code == 200
    assert captured["rid"] == "ctx-42"


# --- metrics --------------------------------------------------------------
def test_metrics_increments():
    from app.api.ops import inc_counter, reset_metrics, set_gauge

    reset_metrics()
    inc_counter("requests_total", 2)
    inc_counter("provider_failures_total", 1)
    set_gauge("queue_depth", 7)
    set_gauge("worker_up", 1)

    app = _app_with_router()
    c = TestClient(app)
    r = c.get("/metrics")
    assert r.status_code == 200
    data = r.json()
    # flat + nested compatibility
    assert (data.get("requests_total") or data.get("counters", {}).get("requests_total")) == 2
    assert (data.get("provider_failures_total") or data.get("counters", {}).get("provider_failures_total")) == 1
    assert (data.get("queue_depth") or data.get("gauges", {}).get("queue_depth")) == 7
    assert (data.get("worker_up") or data.get("gauges", {}).get("worker_up")) == 1
    assert "ratelimit_backend" in data


def test_metrics_reset_safe():
    from app.api.ops import inc_counter, reset_metrics

    reset_metrics()
    inc_counter("requests_total", 5)
    reset_metrics()
    app = _app_with_router()
    c = TestClient(app)
    r = c.get("/metrics")
    data = r.json()
    val = data.get("requests_total")
    if val is None:
        val = data.get("counters", {}).get("requests_total")
    assert val == 0


def test_metrics_all_counter_names_present():
    from app.api.ops import get_metrics, reset_metrics

    reset_metrics()
    data = get_metrics()
    counters = data.get("counters", data)
    for name in ("requests_total", "provider_failures_total", "routing_decisions_total", "budget_failures_total", "escalation_total"):
        assert name in counters or name in data
    gauges = data.get("gauges", data)
    for name in ("queue_depth", "worker_up"):
        assert name in gauges or name in data


# --- readyz ----------------------------------------------------------------
def test_readyz_ok():
    from app.core.deps import get_db

    app = _app_with_router()

    class OkSession:
        def execute(self, *a, **k):
            return None

        def close(self):
            pass

    def override():
        yield OkSession()

    app.dependency_overrides[get_db] = override
    c = TestClient(app)
    r = c.get("/readyz")
    assert r.status_code == 200
    assert r.json().get("status") in ("ok", "healthy")
    assert "db" in r.json()


def test_readyz_503_on_db_failure():
    from app.core.deps import get_db

    app = _app_with_router()

    class BrokenSession:
        def execute(self, *a, **k):
            raise RuntimeError("db down")

        def close(self):
            pass

    def override():
        yield BrokenSession()

    app.dependency_overrides[get_db] = override
    c = TestClient(app)
    r = c.get("/readyz")
    assert r.status_code == 503
    assert "db" in r.json()


# --- redis fallback --------------------------------------------------------
def test_redis_fallback_behavior(monkeypatch):
    import app.services.rate_limit as rl

    monkeypatch.setattr(rl, "_redis_lib", None)
    rl.reset_rate_limits()
    assert rl.get_backend() == "memory"

    # functional: limit 1
    rl.check_rate_limit("fallback-key", limit=1, window_seconds=60)
    with pytest.raises(Exception):
        rl.check_rate_limit("fallback-key", limit=1, window_seconds=60)

    # reset clears state
    rl.reset_rate_limits()
    rl.check_rate_limit("fallback-key", limit=1, window_seconds=60)


def test_rate_limit_backend_flag_in_metrics():
    import app.services.rate_limit as rl

    rl.reset_rate_limits()
    # force memory backend
    import app.services.rate_limit as _rl

    _rl._redis_lib = None
    _rl.reset_rate_limits()
    app = _app_with_router()
    c = TestClient(app)
    r = c.get("/metrics")
    data = r.json()
    assert data.get("ratelimit_backend") == "memory"


# --- backup round trip -----------------------------------------------------
def test_backup_sqlite_roundtrip(tmp_path):
    db_path = tmp_path / "app.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.execute("INSERT INTO t VALUES (42)")
    conn.commit()
    conn.close()

    url = f"sqlite:///{db_path}"
    backup_dir = tmp_path / "backups"

    from backup import backup_database
    from restore import restore_database

    backup_path = backup_database(str(backup_dir), database_url=url, i_am_sure=True)
    assert Path(backup_path).exists()

    # mutate
    conn = sqlite3.connect(str(db_path))
    conn.execute("DELETE FROM t")
    conn.commit()
    conn.close()

    restore_database(str(backup_path), database_url=url, i_am_sure=True)

    conn = sqlite3.connect(str(db_path))
    val = conn.execute("SELECT x FROM t").fetchone()[0]
    conn.close()
    assert val == 42


def test_backup_refuses_production_without_i_am_sure(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    from pydantic import ValidationError

    try:
        from app.core.config import Settings

        Settings()
    except ValidationError:
        pass
    # Simulate production by monkeypatching _is_production in backup module.
    import backup

    monkeypatch.setattr(backup, "_is_production", lambda: True)
    with pytest.raises(PermissionError):
        backup.backup_database("/tmp/whatever", database_url="sqlite:///tmp/x.db", i_am_sure=False)