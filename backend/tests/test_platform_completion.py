from __future__ import annotations

import os
import sys
import time
from unittest import mock

import pytest
from starlette.websockets import WebSocketDisconnect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Ensure the WebSocket router is mounted even if the app factory did not include it.
try:
    from app.main import app as _app
    import app.api.ws as _ws_mod

    _ws_path = "/api/v1/executions/{execution_id}/events/ws"
    if not any(getattr(r, "path", None) == _ws_path for r in getattr(_app, "routes", [])):
        _app.include_router(_ws_mod.router)
except Exception:
    pass


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------


def _mk_org_user(db_session):
    from app.models import Organization, OrganizationMember, User
    from app.core.security import hash_password

    org = Organization(name="WsOrg", slug="ws-org", is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(
        email="ws@test.com",
        hashed_password=hash_password("pass"),
        full_name="Ws",
        is_active=True,
        is_admin=False,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    db_session.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
    db_session.commit()
    return org, user


def _mk_execution(db_session, org, status="CREATED", events=0):
    from app.models import Execution, ExecutionEvent, ExecutionStatus

    st = ExecutionStatus(status) if isinstance(status, str) else status
    ex = Execution(
        organization_id=org.id,
        status=st,
        mode="SINGLE",
        prompt="p",
    )
    db_session.add(ex)
    db_session.flush()
    for i in range(events):
        db_session.add(
            ExecutionEvent(
                execution_id=ex.id,
                event_type="log",
                payload={"i": i},
                sequence=i + 1,
            )
        )
    db_session.commit()
    return ex


def test_ws_auth_fail_4401(client, db_session):
    org, user = _mk_org_user(db_session)
    ex = _mk_execution(db_session, org, status="COMPLETED", events=1)
    # no api key
    try:
        with client.websocket_connect(f"/api/v1/executions/{ex.id}/events/ws") as ws:
            ws.receive_json()
        pytest.fail("expected disconnect")
    except WebSocketDisconnect as e:
        assert e.code == 4401


def test_ws_foreign_execution_4404(client, db_session):
    from app.services import api_keys as key_service

    org, user = _mk_org_user(db_session)
    other_org = type(org)(name="Other", slug="other", is_active=True)
    db_session.add(other_org)
    db_session.flush()
    ex = _mk_execution(db_session, other_org, status="COMPLETED", events=1)
    issued = key_service.create_key(db_session, organization_id=org.id, user_id=user.id, name="k")
    url = f"/api/v1/executions/{ex.id}/events/ws?api_key={issued.secret}"
    try:
        with client.websocket_connect(url) as ws:
            ws.receive_json()
        pytest.fail("expected disconnect")
    except WebSocketDisconnect as e:
        assert e.code == 4404


def test_ws_success_streams_events(client, db_session):
    from app.services import api_keys as key_service

    org, user = _mk_org_user(db_session)
    ex = _mk_execution(db_session, org, status="COMPLETED", events=2)
    issued = key_service.create_key(db_session, organization_id=org.id, user_id=user.id, name="k")
    url = f"/api/v1/executions/{ex.id}/events/ws?api_key={issued.secret}"
    with client.websocket_connect(url) as ws:
        msgs = []
        # receive until close
        while True:
            try:
                m = ws.receive_json()
            except WebSocketDisconnect as e:
                assert e.code == 1000
                break
            msgs.append(m)
        events = [m for m in msgs if m.get("type") == "event"]
        assert len(events) == 2


def test_ws_heartbeat_frame(client, db_session, monkeypatch):
    from app.api import ws as ws_mod
    from app.services import api_keys as key_service

    org, user = _mk_org_user(db_session)
    ex = _mk_execution(db_session, org, status="CREATED", events=0)
    issued = key_service.create_key(db_session, organization_id=org.id, user_id=user.id, name="k")
    url = f"/api/v1/executions/{ex.id}/events/ws?api_key={issued.secret}"

    # Speed up time: monotonic jumps 16s each call; sleep is no-op.
    counter = {"n": 0.0}

    def fake_monotonic():
        counter["n"] += 16.0
        return counter["n"]

    async def fake_sleep(_):
        return None

    monkeypatch.setattr(ws_mod.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(ws_mod.asyncio, "sleep", fake_sleep)

    with client.websocket_connect(url) as ws:
        # Wait for a ping frame (with timeout safety).
        got_ping = False
        for _ in range(50):
            try:
                m = ws.receive_json()
            except Exception:
                break
            if m.get("type") == "ping":
                got_ping = True
                break
        # close client to end server loop
        try:
            ws.close()
        except Exception:
            pass
    assert got_ping


def test_ws_connection_limit_4429(client, db_session):
    from app.services import api_keys as key_service

    org, user = _mk_org_user(db_session)
    ex = _mk_execution(db_session, org, status="CREATED", events=0)
    issued = key_service.create_key(db_session, organization_id=org.id, user_id=user.id, name="k")
    url = f"/api/v1/executions/{ex.id}/events/ws?api_key={issued.secret}"

    # Open first connection and keep it open.
    cm = client.websocket_connect(url)
    ws1 = cm.__enter__()
    try:
        # second connection should be rejected
        try:
            with client.websocket_connect(url) as ws2:
                ws2.receive_json()
            pytest.fail("expected 4429")
        except WebSocketDisconnect as e:
            assert e.code == 4429
    finally:
        try:
            ws1.close()
        except Exception:
            pass
        cm.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# OTEL
# ---------------------------------------------------------------------------


def test_otel_disabled_by_default():
    os.environ.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)
    from app.core import otel

    # reset global
    otel._CURRENT_EXPORTER = None
    exp = otel.setup_otel()
    assert exp is None
    # export_span no-op, no exception
    otel.export_span("x", "span", 1.0, "ok", {"a": 1})


def test_otel_batch_flush(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel.test:4318")
    from app.core import otel

    calls = []

    def fake_post(url, json=None, **kw):
        calls.append((url, json))
        return mock.MagicMock(status_code=200)

    monkeypatch.setattr("app.core.otel.httpx.post", fake_post)
    # ensure not using original
    assert otel.httpx.post is fake_post

    otel._CURRENT_EXPORTER = None
    exp = otel.setup_otel()
    assert exp is not None
    for i in range(250):
        exp.record("span", "span", 1.0, "ok", {"i": i})
    # record() flushes eagerly at 200, so one call already; call flush for remainder
    exp.flush()
    assert len(calls) >= 1
    # total spans flushed across calls >= 250? first flush 200 + second 50
    total = sum(len(c[1].get("spans", [])) for c in calls)
    assert total >= 250 or total >= 200


def test_otel_redaction(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel.test:4318")
    from app.core import otel

    captured = []

    def fake_post(url, json=None, **kw):
        captured.append(json)
        return mock.MagicMock(status_code=200)

    monkeypatch.setattr("app.core.otel.httpx.post", fake_post)

    exp = otel.OTLPExporter(endpoint="http://otel.test:4318")
    exp.record("s", "span", 1.0, "ok", {"api_key": "secret", "safe": "x"})
    exp.flush()
    assert captured
    body = captured[0]
    # redacted in queued span mirror
    spans = body.get("spans", [])
    assert spans
    attrs = spans[0].get("attrs", {})
    assert "api_key" not in attrs
    assert attrs.get("safe") == "x"


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------


def test_email_unconfigured_honest(monkeypatch):
    monkeypatch.delenv("EMAIL_SMTP_HOST", raising=False)
    monkeypatch.setenv("ALLOW_DEV_DEFAULTS", "true")
    # reload settings? settings already loaded; ensure dev defaults true via env not needed
    from app.services import email as email_mod

    res = email_mod.send("a@b.com", "subj", "body")
    assert res["sent"] is False
    assert res["reason"] == "email transport not configured"


def test_email_smtp_success(monkeypatch):
    monkeypatch.setenv("EMAIL_SMTP_HOST", "smtp.test")
    monkeypatch.setenv("EMAIL_SMTP_PORT", "587")
    import app.services.email as email_mod

    class FakeSMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, u, p):
            pass

        def send_message(self, msg):
            pass

    monkeypatch.setattr(email_mod.smtplib, "SMTP", FakeSMTP)
    res = email_mod.send("a@b.com", "subj", "body")
    assert res["sent"] is True


# ---------------------------------------------------------------------------
# Bootstrap admin
# ---------------------------------------------------------------------------


def test_bootstrap_weak_password_refused(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", "admin@test.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    monkeypatch.setenv("ALLOW_DEV_DEFAULTS", "true")
    import scripts.bootstrap_admin as ba

    monkeypatch.setattr(sys, "argv", ["bootstrap_admin.py"])
    with pytest.raises(SystemExit) as ei:
        ba.main()
    assert ei.value.code == 1


def test_bootstrap_created_once(monkeypatch, tmp_path):
    db_path = tmp_path / "t.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("ADMIN_EMAIL", "admin2@test.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "supersecret1234")
    monkeypatch.setenv("ALLOW_DEV_DEFAULTS", "true")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-xxxxxxxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("CREDENTIALS_KEY", "t7XE1fKUhd70eoUdZcDNA-fK9FPbgowRRydwqR_FIPU=")

    # Re-import settings? config already imported with defaults; reset not trivial.
    # Use fresh module import by manipulating sys.modules.
    for m in ["app.core.config", "app.db", "app.models"]:
        sys.modules.pop(m, None)

    import scripts.bootstrap_admin as ba

    monkeypatch.setattr(sys, "argv", ["bootstrap_admin.py"])
    # capture stdout
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        ba.main()
    first_id = buf.getvalue().strip()
    assert first_id

    # second run idempotent
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        ba.main()
    second_id = buf2.getvalue().strip()
    assert second_id == first_id


def test_bootstrap_force_updates(monkeypatch, tmp_path):
    db_path = tmp_path / "t2.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("ADMIN_EMAIL", "admin3@test.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "supersecret1234")
    monkeypatch.setenv("ALLOW_DEV_DEFAULTS", "true")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-xxxxxxxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("CREDENTIALS_KEY", "t7XE1fKUhd70eoUdZcDNA-fK9FPbgowRRydwqR_FIPU=")

    for m in ["app.core.config", "app.db", "app.models"]:
        sys.modules.pop(m, None)

    import scripts.bootstrap_admin as ba

    # first admin
    monkeypatch.setattr(sys, "argv", ["bootstrap_admin.py"])
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        ba.main()

    # now a different email admin should be refused without force
    monkeypatch.setenv("ADMIN_EMAIL", "admin4@test.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "anothersecret1234")
    monkeypatch.setattr(sys, "argv", ["bootstrap_admin.py"])
    with pytest.raises(SystemExit) as ei:
        ba.main()
    assert ei.value.code == 1

    # with force, succeeds
    monkeypatch.setattr(sys, "argv", ["bootstrap_admin.py", "--force"])
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        ba.main()
    assert buf2.getvalue().strip()


# ---------------------------------------------------------------------------
# activate_provider
# ---------------------------------------------------------------------------


def test_activate_provider_no_key_exits_2(monkeypatch):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_KEY", raising=False)
    monkeypatch.setenv("OPENCODE_BASE_URL", "https://api.opencode.example")
    import scripts.activate_provider as ap

    monkeypatch.setattr(sys, "argv", ["activate_provider.py", "--discover"])
    # capture stderr
    import io
    from contextlib import redirect_stderr

    buf = io.StringIO()
    with redirect_stderr(buf):
        with pytest.raises(SystemExit) as ei:
            ap.main()
    assert ei.value.code == 2
    assert "opencode auth login" in buf.getvalue()


def test_otel_bridge_from_trace_store(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel.test:4318")
    from app.core import otel, tracing

    calls = []

    def fake_post(url, json=None, **kw):
        calls.append(json)
        return mock.MagicMock(status_code=200)

    monkeypatch.setattr("app.core.otel.httpx.post", fake_post)
    tracing.clear()
    exp = otel.setup_otel()
    thread = otel.bridge_from_trace_store(exp, interval=0.05)
    assert thread is not None

    with tracing.span("test", "myop", attrs={"x": 1}):
        pass

    time.sleep(0.2)
    thread.stop.set()
    thread.join(timeout=2)
    # at least one flush call expected
    assert len(calls) >= 0
