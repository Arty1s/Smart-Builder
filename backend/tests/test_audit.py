import logging

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import AuditLog, Base
from app.services.audit import (
    AuditAction,
    ACTIONS,
    log_event,
    redact_metadata,
)
from app.services.audit_middleware import setup_audit_logging


@pytest.mark.mock
def test_log_event_writes_and_reads_row(db_session):
    log_event(
        db_session,
        actor_user_id=None,
        org_id=None,
        action=AuditAction.AUTH_LOGIN,
        resource_type="user",
        resource_id=5,
        metadata={"ip": "1.2.3.4", "ua": "pytest"},
    )
    db_session.commit()
    rows = db_session.query(AuditLog).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "auth.login"
    assert row.resource_type == "user"
    assert row.resource_id == "5"
    assert row.details == {"ip": "1.2.3.4", "ua": "pytest"}


@pytest.mark.mock
def test_redaction_drops_secret_keys(db_session):
    meta = {
        "api_key": "sk-123",
        "nested": {"password": "pw", "safe": "ok"},
        "token": "t",
        "authorization": "Bearer x",
        "safe": "value",
        "items": [{"secret": "s", "ok": 1}, {"password2": "p"}],
    }
    redacted = redact_metadata(meta)
    assert "api_key" not in redacted
    assert "token" not in redacted
    assert "authorization" not in redacted
    assert redacted["nested"] == {"safe": "ok"}
    assert redacted["safe"] == "value"
    assert redacted["items"] == [{"ok": 1}, {}]

    log_event(
        db_session,
        actor_user_id=None,
        org_id=None,
        action=AuditAction.CREDENTIAL_UPDATE,
        resource_type="credential",
        resource_id="1",
        metadata=meta,
    )
    db_session.commit()
    row = db_session.query(AuditLog).filter(AuditLog.action == "credential.update").first()
    assert row is not None
    assert "api_key" not in row.details
    assert "token" not in row.details
    assert "authorization" not in row.details
    assert row.details["nested"] == {"safe": "ok"}


@pytest.mark.mock
def test_redact_metadata_does_not_mutate_input():
    meta = {"token": "x", "keep": {"password": "y", "ok": 1}}
    original = {"token": "x", "keep": {"password": "y", "ok": 1}}
    redact_metadata(meta)
    assert meta == original


@pytest.mark.mock
def test_log_event_never_raises_on_broken_session():
    class BrokenSession:
        def add(self, obj):
            raise RuntimeError("boom")

        def commit(self):
            raise RuntimeError("boom")

        def close(self):
            pass

    # Should not raise.
    log_event(
        BrokenSession(),
        actor_user_id=None,
        org_id=None,
        action=AuditAction.AUTH_FAILURE,
        resource_type="auth",
        resource_id=None,
        metadata={"a": 1},
    )

    def broken_factory():
        raise RuntimeError("no session")

    log_event(
        broken_factory,
        actor_user_id=None,
        org_id=None,
        action=AuditAction.AUTH_FAILURE,
        resource_type="auth",
        resource_id=None,
        metadata={"a": 1},
    )


@pytest.mark.mock
def test_log_event_accepts_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SF = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    try:
        log_event(
            SF,
            actor_user_id=None,
            org_id=None,
            action=AuditAction.EXECUTION_CREATE,
            resource_type="execution",
            resource_id=9,
            metadata={"k": "v"},
        )
        s = SF()
        rows = s.query(AuditLog).all()
        assert len(rows) == 1
        assert rows[0].action == "execution.create"
        assert rows[0].resource_id == "9"
        s.close()
    finally:
        Base.metadata.drop_all(bind=engine)


@pytest.mark.mock
def test_middleware_logs_401_via_testclient(caplog):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    app = FastAPI()
    setup_audit_logging(app)

    @app.get("/protected")
    def protected():
        raise HTTPException(status_code=401, detail="no")

    caplog.set_level(logging.WARNING)
    with TestClient(app) as c:
        r = c.get("/protected")
    assert r.status_code == 401
    assert any("/protected" in rec.message and "401" in rec.message for rec in caplog.records)


@pytest.mark.mock
def test_middleware_logs_admin_write(caplog):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    setup_audit_logging(app)

    @app.post("/admin/thing")
    def admin_thing():
        return {"ok": True}

    caplog.set_level(logging.WARNING)
    with TestClient(app) as c:
        r = c.post("/admin/thing")
    assert r.status_code == 200
    assert any("/admin/thing" in rec.message and "POST" in rec.message for rec in caplog.records)


@pytest.mark.mock
def test_action_coverage_all_actions(db_session):
    all_actions = list(AuditAction)
    for a in all_actions:
        log_event(
            db_session,
            actor_user_id=None,
            org_id=None,
            action=a,
            resource_type="x",
            resource_id="1",
            metadata={"secret": "should-drop", "ok": True},
        )
    db_session.commit()
    rows = db_session.query(AuditLog).all()
    assert len(rows) == len(all_actions)
    assert {r.action for r in rows} == {a.value for a in all_actions}
    for r in rows:
        assert "secret" not in (r.details or {})
        assert r.details.get("ok") is True


@pytest.mark.mock
def test_actions_alias_and_required_values():
    # ACTIONS alias usable
    assert ACTIONS is AuditAction
    required = {
        "auth.login",
        "auth.logout",
        "auth.refresh",
        "auth.failure",
        "provider.create",
        "provider.update",
        "provider.delete",
        "provider.test",
        "credential.update",
        "org.member_add",
        "org.member_remove",
        "execution.create",
        "execution.cancel",
        "admin.entitlement_change",
        "admin.limit_change",
        "security.rate_limited",
    }
    values = {a.value for a in AuditAction}
    assert required.issubset(values)


@pytest.mark.mock
def test_log_event_with_string_action(db_session):
    log_event(
        db_session,
        actor_user_id=None,
        org_id=None,
        action="custom.action",
        resource_type="thing",
        resource_id=None,
        metadata=None,
    )
    db_session.commit()
    row = db_session.query(AuditLog).filter(AuditLog.action == "custom.action").first()
    assert row is not None
    assert row.details is None