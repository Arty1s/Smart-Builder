"""Integrations: Telegram, Custom API and MCP connectors (all network faked)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.services.integrations import custom_api as capi
from app.services.integrations import mcp as mcp_mod
from app.services.integrations import service as svc
from app.services.integrations import telegram as tg
from app.services.integrations.base import IntegrationError


def H(token):
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeTelegram:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, token, method, payload=None, timeout=15.0):
        self.calls.append((method, dict(payload or {})))
        if token == "bad":
            raise IntegrationError("Telegram rejected the bot token.", status="needs_auth")
        if method == "getMe":
            return {"id": 42, "username": "skept_test_bot", "is_bot": True}
        if method == "sendMessage":
            return {"message_id": len(self.calls)}
        if method == "getWebhookInfo":
            return {"url": "https://x", "pending_update_count": 0}
        return True

    def sent(self):
        return [p for m, p in self.calls if m == "sendMessage"]


@pytest.fixture
def fake_tg(monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setattr(tg, "telegram_request", fake)
    monkeypatch.setenv("PUBLIC_API_URL", "https://app.example.com/api")
    return fake


def _create_tg(client, token, bot_token="123:abc"):
    r = client.post("/integrations", headers=H(token),
                    json={"kind": "telegram", "data": {"bot_token": bot_token}})
    assert r.status_code == 201, r.text
    return r.json()


def _hook(client, db_session, conn_id, body, secret=None):
    from app.models import IntegrationConnection

    db_session.expire_all()
    conn = db_session.get(IntegrationConnection, conn_id)
    if secret is None:
        secret = svc._load_secrets(conn)["webhook_secret"]
    client.cookies.clear()
    return client.post(
        f"/integrations/hooks/telegram/{conn.webhook_id}",
        headers={"X-Telegram-Bot-Api-Secret-Token": secret},
        content=json.dumps(body),
    )


def _msg(chat_id, text):
    return {"update_id": 1, "message": {"message_id": 7, "text": text,
            "chat": {"id": chat_id, "type": "private", "first_name": "Mahd"},
            "from": {"id": chat_id, "is_bot": False}}}


# ---------------------------------------------------------------------------
# Catalog + tenancy
# ---------------------------------------------------------------------------


def test_catalog_lists_available_and_planned(client, user_token):
    r = client.get("/integrations/catalog", headers=H(user_token))
    assert r.status_code == 200
    items = {i["kind"]: i for i in r.json()["integrations"]}
    assert items["telegram"]["available"] and items["custom_api"]["available"] and items["mcp"]["available"]
    assert items["github"]["available"] is False and items["google"]["available"] is False


def test_unknown_kind_rejected(client, user_token):
    r = client.post("/integrations", headers=H(user_token), json={"kind": "nope", "data": {}})
    assert r.status_code == 400


def test_other_users_cannot_see_connection(client, user_token, admin_token, fake_tg):
    conn = _create_tg(client, user_token)
    assert client.get(f"/integrations/{conn['id']}", headers=H(admin_token)).status_code == 404
    assert client.get("/integrations", headers=H(admin_token)).json() == []
    assert client.delete(f"/integrations/{conn['id']}", headers=H(admin_token)).status_code == 404


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


def test_telegram_connect_sets_webhook_and_hides_secrets(client, user_token, fake_tg):
    conn = _create_tg(client, user_token)
    assert conn["status"] == "active"
    assert conn["config"]["bot_username"] == "skept_test_bot"
    assert conn["config"]["bot_link"] == "https://t.me/skept_test_bot"
    assert conn["config"]["link_code"]
    assert "123:abc" not in json.dumps(conn)
    assert conn["secrets_set"] == ["bot_token"]
    set_wh = [p for m, p in fake_tg.calls if m == "setWebhook"][0]
    assert set_wh["url"].startswith("https://app.example.com/api/integrations/hooks/telegram/")
    assert len(set_wh["secret_token"]) >= 32


def test_telegram_bad_token_reports_needs_auth(client, user_token, fake_tg):
    conn = _create_tg(client, user_token, bot_token="bad")
    assert conn["status"] == "needs_auth"


def test_telegram_without_public_url(client, user_token, fake_tg, monkeypatch):
    monkeypatch.delenv("PUBLIC_API_URL", raising=False)
    monkeypatch.delenv("DOMAIN", raising=False)
    conn = _create_tg(client, user_token)
    assert conn["status"] == "needs_public_url"
    assert not any(m == "setWebhook" for m, _ in fake_tg.calls)


def test_telegram_webhook_rejects_wrong_secret(client, db_session, user_token, fake_tg):
    conn = _create_tg(client, user_token)
    r = _hook(client, db_session, conn["id"], _msg(5, "hi"), secret="wrong")
    assert r.status_code == 401
    assert fake_tg.sent() == []


def test_telegram_private_until_linked(client, db_session, user_token, fake_tg, monkeypatch):
    conn = _create_tg(client, user_token)
    started = []
    monkeypatch.setattr(svc, "_run_prompt", lambda *a, **k: started.append(a))

    r = _hook(client, db_session, conn["id"], _msg(5, "build me a site"))
    assert r.status_code == 200
    assert "private" in fake_tg.sent()[-1]["text"]
    assert started == []

    _hook(client, db_session, conn["id"], _msg(5, "/link wrongcode"))
    assert "doesn't match" in fake_tg.sent()[-1]["text"]

    code = conn["config"]["link_code"]
    _hook(client, db_session, conn["id"], _msg(5, f"/link {code}"))
    assert "Linked" in fake_tg.sent()[-1]["text"]
    view = client.get(f"/integrations/{conn['id']}", headers=H(user_token)).json()
    assert view["config"]["allowed_chats"][0]["id"] == "5"

    _hook(client, db_session, conn["id"], _msg(5, "build me a site"))
    assert len(started) == 1


def test_telegram_message_runs_and_reply_is_delivered(client, db_session, user_token, fake_tg, monkeypatch):
    from app.api import executions as exec_api
    from app.models import Execution, ExecutionEvent, ExecutionStatus, IntegrationEvent, Message
    from app.services.run_context import record_message

    conn = _create_tg(client, user_token)
    _hook(client, db_session, conn["id"], _msg(9, f"/link {conn['config']['link_code']}"))

    created = {}

    def fake_create(payload, user, db):
        ex = Execution(organization_id=user.organization_id, user_id=user.id, prompt=payload.prompt,
                       conversation_id=payload.conversation_id, status=ExecutionStatus.QUEUED)
        db.add(ex)
        db.flush()
        record_message(db, ex, "user", payload.prompt)  # as the real one does
        db.commit()
        db.refresh(ex)
        created["id"] = ex.id
        created["payload"] = payload
        return ex

    monkeypatch.setattr(exec_api, "create_execution", fake_create)
    r = _hook(client, db_session, conn["id"], _msg(9, "write a haiku"))
    assert r.status_code == 200
    assert created["payload"].prompt == "write a haiku"
    assert created["payload"].conversation_id is not None
    assert any(m == "sendChatAction" for m, _ in fake_tg.calls)

    # Not finished yet: nothing is sent.
    before = len(fake_tg.sent())
    assert svc.deliver_pending_replies(db_session) == 0
    assert len(fake_tg.sent()) == before

    ex = db_session.get(Execution, created["id"])
    ex.status = ExecutionStatus.COMPLETED
    db_session.add(ExecutionEvent(execution_id=ex.id, event_type="COMPLETED", sequence=5,
                                  payload={"output": "Autumn moon rises"}))
    db_session.commit()
    assert svc.deliver_pending_replies(db_session) == 1
    last = fake_tg.sent()[-1]
    assert last == {"chat_id": "9", "text": "Autumn moon rises"}
    ev = db_session.query(IntegrationEvent).filter_by(execution_id=ex.id).one()
    assert ev.status == "delivered"
    roles = [m.role for m in db_session.query(Message).filter_by(conversation_id=ex.conversation_id)]
    assert roles == ["user", "assistant"]
    # Idempotent.
    assert svc.deliver_pending_replies(db_session) == 0


def test_telegram_send_message_tool_only_to_linked_chats(client, db_session, user_token, fake_tg):
    conn = _create_tg(client, user_token)
    r = client.post(f"/integrations/{conn['id']}/tools/send_message", headers=H(user_token),
                    json={"arguments": {"text": "hello"}})
    assert r.status_code == 400 and "No linked chats" in r.json()["detail"]
    _hook(client, db_session, conn["id"], _msg(11, f"/link {conn['config']['link_code']}"))
    r = client.post(f"/integrations/{conn['id']}/tools/send_message", headers=H(user_token),
                    json={"arguments": {"text": "hello", "chat_id": "999"}})
    assert r.status_code == 400
    r = client.post(f"/integrations/{conn['id']}/tools/send_message", headers=H(user_token),
                    json={"arguments": {"text": "hello"}})
    assert r.status_code == 200, r.text
    assert fake_tg.sent()[-1] == {"chat_id": "11", "text": "hello"}


def test_telegram_delete_removes_webhook(client, user_token, fake_tg):
    conn = _create_tg(client, user_token)
    assert client.delete(f"/integrations/{conn['id']}", headers=H(user_token)).status_code == 200
    assert any(m == "deleteWebhook" for m, _ in fake_tg.calls)
    assert client.get(f"/integrations/{conn['id']}", headers=H(user_token)).status_code == 404


def test_split_message_respects_limit():
    parts = tg.split_message("a" * 9000)
    assert len(parts) == 3 and all(len(p) <= tg.MAX_MESSAGE for p in parts)


# ---------------------------------------------------------------------------
# Custom API
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status=200, data=None, text=None, headers=None):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else json.dumps(data)
        self.headers = headers or {"content-type": "application/json"}

    def json(self):
        if self._data is None:
            return json.loads(self.text)
        return self._data


@pytest.fixture
def fake_http(monkeypatch):
    calls = []

    def fake(method, url, **kwargs):
        calls.append(SimpleNamespace(method=method, url=url, **kwargs))
        return FakeResponse(200, {"ok": True, "url": url})

    monkeypatch.setattr(capi, "http_request", fake)
    monkeypatch.setattr(capi, "check_outbound_url", lambda url: url)
    return calls


OPENAPI = {
    "openapi": "3.0.0",
    "paths": {
        "/files/{key}": {"get": {"operationId": "getFile", "summary": "Get a file",
                                 "parameters": [{"name": "key", "in": "path", "required": True},
                                                {"name": "depth", "in": "query"}]}},
        "/files/{key}/comments": {"post": {"operationId": "postComment", "requestBody": {}}},
    },
}


def _create_api(client, token, **data):
    body = {"base_url": "https://api.figma.example/v1", "auth_type": "header",
            "auth_name": "X-Figma-Token", "token": "figd_secret"}
    body.update(data)
    r = client.post("/integrations", headers=H(token), json={"kind": "custom_api", "name": "Figma", "data": body})
    assert r.status_code == 201, r.text
    return r.json()


def test_custom_api_request_uses_auth_and_stays_under_base(client, user_token, fake_http):
    conn = _create_api(client, user_token)
    assert conn["status"] == "active"
    assert "figd_secret" not in json.dumps(conn)
    r = client.post(f"/integrations/{conn['id']}/tools/request", headers=H(user_token),
                    json={"arguments": {"path": "/me", "query": {"a": 1}}})
    assert r.status_code == 200, r.text
    call = fake_http[-1]
    assert call.url == "https://api.figma.example/v1/me"
    assert call.headers["X-Figma-Token"] == "figd_secret"
    assert call.params == {"a": 1}
    assert r.json()["result"]["untrusted"] is True

    for bad in ("https://evil.example/x", "//evil.example/x", "../../other"):
        r = client.post(f"/integrations/{conn['id']}/tools/request", headers=H(user_token),
                        json={"arguments": {"path": bad}})
        assert r.status_code == 400, bad


def test_custom_api_is_read_only_by_default(client, user_token, fake_http):
    conn = _create_api(client, user_token)
    r = client.post(f"/integrations/{conn['id']}/tools/request", headers=H(user_token),
                    json={"arguments": {"method": "DELETE", "path": "/files/1"}})
    assert r.status_code == 400 and "read-only" in r.json()["detail"]


def test_custom_api_openapi_endpoints_become_tools(client, user_token, fake_http):
    conn = _create_api(client, user_token, openapi_spec=json.dumps(OPENAPI))
    assert conn["config"]["endpoints"] == 2
    tools = client.get(f"/integrations/{conn['id']}/tools", headers=H(user_token)).json()["tools"]
    names = [t["name"] for t in tools]
    assert "getfile" in names and "postcomment" not in names  # writes hidden while read-only
    r = client.post(f"/integrations/{conn['id']}/tools/getfile", headers=H(user_token),
                    json={"arguments": {"key": "a/b", "depth": 2}})
    assert r.status_code == 200, r.text
    assert fake_http[-1].url == "https://api.figma.example/v1/files/a%2Fb"
    assert fake_http[-1].params["depth"] == 2
    r = client.post(f"/integrations/{conn['id']}/tools/getfile", headers=H(user_token), json={"arguments": {}})
    assert r.status_code == 400


def test_custom_api_blocks_private_addresses(client, user_token):
    r = client.post("/integrations", headers=H(user_token), json={"kind": "custom_api", "data": {
        "base_url": "http://127.0.0.1:8000", "auth_type": "none"}})
    assert r.status_code == 201
    assert r.json()["status"] == "error"


# ---------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------


class FakeMcpServer:
    """Speaks either the legacy handshake or the stateless 2026 revision."""

    def __init__(self, stateless=False, sse=False, auth=None):
        self.stateless = stateless
        self.sse = sse
        self.auth = auth
        self.requests: list[tuple[dict, dict]] = []

    def __call__(self, url, *, headers, body, timeout=30.0):
        self.requests.append((dict(headers), body))
        if self.auth and headers.get("Authorization") != f"Bearer {self.auth}":
            return FakeResponse(401, {"error": "unauthorized"})
        method = body.get("method")
        if "id" not in body:
            return FakeResponse(202, {}, text="")
        if method == "initialize":
            if self.stateless:
                return self._reply(body, error={"code": -32601, "message": "Method not found"})
            return self._reply(body, {"protocolVersion": "2025-11-25", "serverInfo": {"name": "fake"},
                                      "capabilities": {"tools": {}}}, headers={"mcp-session-id": "s-1"})
        if method == "server/discover":
            return self._reply(body, {"serverInfo": {"name": "fake-stateless"}, "supportedVersions": ["2026-07-28"]})
        if self.stateless:
            assert body["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
            assert headers.get("Mcp-Method") == method
        else:
            assert headers.get("Mcp-Session-Id") == "s-1"
        if method == "tools/list":
            if not body["params"].get("cursor"):
                return self._reply(body, {"tools": [{"name": "search", "description": "Search pages",
                                                     "inputSchema": {"type": "object"},
                                                     "annotations": {"readOnlyHint": True}}],
                                          "nextCursor": "p2"})
            return self._reply(body, {"tools": [{"name": "create_page", "description": "Create a page"}]})
        if method == "tools/call":
            return self._reply(body, {"content": [{"type": "text", "text": f"called {body['params']['name']}"}],
                                      "structuredContent": {"n": 1}})
        return self._reply(body, error={"code": -32601, "message": "nope"})

    def _reply(self, body, result=None, error=None, headers=None):
        msg = {"jsonrpc": "2.0", "id": body["id"]}
        if error:
            msg["error"] = error
        else:
            msg["result"] = result
        h = dict(headers or {})
        if self.sse:
            h["content-type"] = "text/event-stream"
            return FakeResponse(200, None, text=f"event: message\ndata: {json.dumps(msg)}\n\n", headers=h)
        h["content-type"] = "application/json"
        return FakeResponse(200, msg, headers=h)


def _create_mcp(client, user_tok, server, monkeypatch, **data):
    monkeypatch.setattr(mcp_mod, "http_post", server)
    monkeypatch.setattr(mcp_mod, "check_outbound_url", lambda url: url)
    body = {"url": "https://mcp.example.com/mcp", "auth_type": "bearer", "token": "tok"}
    body.update(data)
    r = client.post("/integrations", headers=H(user_tok), json={"kind": "mcp", "name": "Notion", "data": body})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("stateless,sse", [(False, False), (False, True), (True, False)])
def test_mcp_lists_and_calls_tools(client, user_token, monkeypatch, stateless, sse):
    server = FakeMcpServer(stateless=stateless, sse=sse, auth="tok")
    conn = _create_mcp(client, user_token, server, monkeypatch)
    assert conn["status"] == "active", conn
    assert conn["tool_count"] == 2
    assert "tok" not in json.dumps(conn["config"])
    tools = client.get(f"/integrations/{conn['id']}/tools", headers=H(user_token)).json()["tools"]
    by_name = {t["name"]: t for t in tools}
    assert by_name["search"]["side_effects"] is False
    assert by_name["create_page"]["side_effects"] is True
    r = client.post(f"/integrations/{conn['id']}/tools/search", headers=H(user_token),
                    json={"arguments": {"q": "x"}})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["text"] == "called search"
    assert r.json()["result"]["structured"] == {"n": 1}
    r = client.post(f"/integrations/{conn['id']}/tools/unknown", headers=H(user_token), json={"arguments": {}})
    assert r.status_code == 400


def test_mcp_needs_auth(client, user_token, monkeypatch):
    server = FakeMcpServer(auth="right")
    conn = _create_mcp(client, user_token, server, monkeypatch, token="wrong")
    assert conn["status"] == "needs_auth"


def test_tools_for_user_prefixes_names(client, db_session, user_token, monkeypatch, fake_tg):
    server = FakeMcpServer(auth="tok")
    mcp_conn = _create_mcp(client, user_token, server, monkeypatch)
    _create_tg(client, user_token)
    from app.models import User

    user = db_session.query(User).filter_by(email="user@test.com").one()
    tools = svc.tools_for_user(db_session, organization_id=user.organization_id, user_id=user.id)
    names = {t["name"] for t in tools}
    assert f"mcp_{mcp_conn['id']}__search" in names
    assert any(n.startswith("telegram_") and n.endswith("__send_message") for n in names)


def test_sse_parser_handles_multiple_events():
    text = 'data: {"jsonrpc":"2.0","method":"notifications/progress"}\n\ndata: {"jsonrpc":"2.0","id":3,"result":{}}\n\n'
    msgs = mcp_mod._parse_sse(text)
    assert len(msgs) == 2 and msgs[1]["id"] == 3


def test_telegram_message_creates_real_execution(client, db_session, user_token, fake_tg):
    """End-to-end through the real create_execution (no fake)."""
    from app.models import Execution, IntegrationEvent

    conn = _create_tg(client, user_token)
    _hook(client, db_session, conn["id"], _msg(21, f"/link {conn['config']['link_code']}"))
    r = _hook(client, db_session, conn["id"], _msg(21, "Summarize what a REST API is in one line"))
    assert r.status_code == 200
    db_session.expire_all()
    ev = db_session.query(IntegrationEvent).filter_by(external_ref="21", event_type="message").one()
    assert ev.status == "waiting"
    ex = db_session.get(Execution, ev.execution_id)
    assert ex is not None and ex.prompt.startswith("Summarize")
    assert ex.conversation_id is not None
