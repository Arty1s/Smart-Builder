"""Remote MCP (Model Context Protocol) server connector over Streamable HTTP.

Supports servers on the classic handshake (``initialize`` + optional
``Mcp-Session-Id``, protocol 2025-03-26 .. 2025-11-25) and on the stateless
2026-07-28 revision (no handshake; protocol version and client info travel in
each request's ``_meta``). Responses may be plain JSON or an SSE stream.

Auth: none, a bearer token, or a custom header the user pastes. Full OAuth 2.1
sign-in for MCP servers is a planned follow-up; servers that demand it report
``needs_auth``.
"""
from __future__ import annotations

import itertools
import json
from typing import Any

import httpx

from .base import (
    ConnectionContext,
    Connector,
    IntegrationError,
    SetupResult,
    ToolDef,
    check_outbound_url,
    truncate,
)

LEGACY_VERSION = "2025-11-25"
STATELESS_VERSION = "2026-07-28"
CLIENT_INFO = {"name": "smart-builder", "version": "1.0"}
MAX_TOOLS = 200

_ids = itertools.count(1)


def http_post(url: str, *, headers: dict, body: dict, timeout: float = 30.0) -> httpx.Response:
    """Transport seam (tests replace it)."""
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        return client.post(url, headers=headers, content=json.dumps(body))


def _parse_sse(text: str) -> list[dict]:
    messages: list[dict] = []
    data_lines: list[str] = []
    for line in text.splitlines() + [""]:
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif line == "":
            if data_lines:
                try:
                    obj = json.loads("\n".join(data_lines))
                    if isinstance(obj, dict):
                        messages.append(obj)
                    elif isinstance(obj, list):
                        messages.extend(x for x in obj if isinstance(x, dict))
                except ValueError:
                    pass
            data_lines = []
    return messages


class McpError(IntegrationError):
    def __init__(self, message: str, *, code: int | None = None, status: str = "error") -> None:
        super().__init__(message, status=status)
        self.code = code


class McpSession:
    def __init__(self, url: str, auth_headers: dict, state: dict | None = None) -> None:
        self.url = url
        self.auth_headers = auth_headers
        state = state or {}
        self.mode = state.get("mode")  # "legacy" | "stateless" | None (unknown)
        self.protocol_version = state.get("protocol_version")
        self.session_id: str | None = None
        self.server_info: dict = {}

    def _headers(self, method: str, name: str | None = None) -> dict:
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "Smart-Builder-MCP/1.0",
        }
        h.update(self.auth_headers)
        if self.protocol_version:
            h["MCP-Protocol-Version"] = self.protocol_version
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        if self.mode == "stateless":
            h["Mcp-Method"] = method
            if name:
                h["Mcp-Name"] = name
        return h

    def _send(self, method: str, params: dict | None = None, *, notify: bool = False,
              name: str | None = None) -> Any:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        req_id = None
        if not notify:
            req_id = next(_ids)
            body["id"] = req_id
        try:
            resp = http_post(self.url, headers=self._headers(method, name), body=body)
        except httpx.HTTPError as exc:
            raise McpError(f"Could not reach the MCP server: {type(exc).__name__}") from exc
        if resp.status_code in (401, 403):
            raise McpError(
                "The MCP server needs sign-in. Add an access token (or wait for OAuth sign-in support).",
                status="needs_auth",
            )
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        if notify:
            return None
        if resp.status_code >= 400:
            # Some servers return JSON-RPC errors with 4xx; try to read them.
            try:
                payload = resp.json()
                if isinstance(payload, dict) and payload.get("error"):
                    err = payload["error"]
                    raise McpError(str(err.get("message") or "MCP error"), code=err.get("code"))
            except ValueError:
                pass
            raise McpError(f"MCP server returned HTTP {resp.status_code}", code=resp.status_code)
        ctype = resp.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            messages = _parse_sse(resp.text)
        else:
            try:
                parsed = resp.json()
            except ValueError as exc:
                raise McpError("MCP server sent a response that isn't JSON") from exc
            messages = parsed if isinstance(parsed, list) else [parsed]
        for msg in messages:
            if isinstance(msg, dict) and msg.get("id") == req_id:
                if msg.get("error"):
                    err = msg["error"]
                    raise McpError(str(err.get("message") or "MCP error"), code=err.get("code"))
                return msg.get("result")
        raise McpError("MCP server sent no reply to the request")

    def _meta(self) -> dict:
        return {
            "io.modelcontextprotocol/protocolVersion": STATELESS_VERSION,
            "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": CLIENT_INFO,
        }

    def open(self) -> None:
        """Pick the protocol mode the server speaks."""
        if self.mode == "stateless":
            self.protocol_version = STATELESS_VERSION
            return
        self.mode = "legacy"
        self.protocol_version = None
        try:
            result = self._send("initialize", {
                "protocolVersion": LEGACY_VERSION,
                "capabilities": {},
                "clientInfo": CLIENT_INFO,
            })
        except McpError as exc:
            if exc.status == "needs_auth":
                raise
            # Stateless (2026-07-28) servers dropped initialize: probe server/discover.
            self.mode = "stateless"
            self.protocol_version = STATELESS_VERSION
            try:
                result = self._send("server/discover", {"_meta": self._meta()})
            except McpError:
                raise exc
            self.server_info = (result or {}).get("serverInfo") or {}
            return
        result = result or {}
        self.protocol_version = result.get("protocolVersion") or LEGACY_VERSION
        self.server_info = result.get("serverInfo") or {}
        try:
            self._send("notifications/initialized", notify=True)
        except McpError:
            pass

    def request(self, method: str, params: dict | None = None, *, name: str | None = None) -> Any:
        params = dict(params or {})
        if self.mode == "stateless":
            meta = dict(params.get("_meta") or {})
            meta.update(self._meta())
            params["_meta"] = meta
        return self._send(method, params, name=name)

    def state(self) -> dict:
        return {"mode": self.mode, "protocol_version": self.protocol_version}


class McpConnector(Connector):
    kind = "mcp"
    label = "MCP server"
    category = "Developer"
    description = (
        "Connect any remote MCP server (Notion, Linear, Stripe, Supabase, GitHub, Figma, your own...) "
        "and its tools become available in Smart-Builder."
    )
    fields = [
        {"name": "url", "label": "Server URL", "type": "text", "required": True,
         "help": "The server's Streamable HTTP endpoint, e.g. https://mcp.example.com/mcp"},
        {"name": "auth_type", "label": "Authentication", "type": "select", "default": "bearer",
         "options": [
             {"value": "bearer", "label": "Access token (Bearer)"},
             {"value": "header", "label": "Custom header"},
             {"value": "none", "label": "None"},
         ]},
        {"name": "auth_name", "label": "Header name", "type": "text",
         "help": "Only for a custom header, e.g. X-API-Key"},
        {"name": "token", "label": "Token / key", "type": "password", "secret": True},
    ]

    def validate(self, config: dict, secrets: dict, *, creating: bool) -> None:
        super().validate(config, secrets, creating=creating)
        auth = config.get("auth_type")
        if auth is not None and auth not in ("bearer", "header", "none"):
            raise IntegrationError("auth_type must be bearer, header or none")
        if auth == "header" and not (config.get("auth_name") or "").strip():
            raise IntegrationError("Enter the header name")

    def _auth_headers(self, ctx: ConnectionContext) -> dict:
        token = ctx.secrets.get("token") or ""
        auth = ctx.config.get("auth_type") or "bearer"
        if not token or auth == "none":
            return {}
        if auth == "header":
            return {str(ctx.config.get("auth_name")).strip(): token}
        return {"Authorization": f"Bearer {token}"}

    def _session(self, ctx: ConnectionContext) -> McpSession:
        url = str(ctx.config.get("url") or "").strip()
        check_outbound_url(url)
        session = McpSession(url, self._auth_headers(ctx), ctx.config.get("protocol") or None)
        session.open()
        return session

    def _fetch_tools(self, session: McpSession) -> list[dict]:
        tools: list[dict] = []
        cursor = None
        for _ in range(10):
            params = {"cursor": cursor} if cursor else {}
            result = session.request("tools/list", params) or {}
            for t in result.get("tools") or []:
                if not isinstance(t, dict) or not t.get("name"):
                    continue
                tools.append({
                    "name": str(t["name"])[:128],
                    "description": str(t.get("description") or "")[:1000],
                    "input_schema": t.get("inputSchema") or {"type": "object", "properties": {}},
                    "read_only": bool((t.get("annotations") or {}).get("readOnlyHint")),
                })
                if len(tools) >= MAX_TOOLS:
                    return tools
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def setup(self, ctx: ConnectionContext) -> SetupResult:
        ctx.update_config(url=str(ctx.config.get("url") or "").strip(),
                          auth_type=ctx.config.get("auth_type") or "bearer")
        try:
            session = self._session(ctx)
            tools = self._fetch_tools(session)
        except McpError as exc:
            if exc.status == "needs_auth":
                return SetupResult(status="needs_auth", detail=str(exc))
            raise
        ctx.update_config(
            protocol=session.state(),
            server_info={k: session.server_info.get(k) for k in ("name", "title", "version")
                         if session.server_info.get(k)},
            tools=tools,
        )
        return SetupResult(status="active", detail=f"{len(tools)} tools available")

    def test(self, ctx: ConnectionContext) -> dict:
        session = self._session(ctx)
        tools = self._fetch_tools(session)
        ctx.update_config(protocol=session.state(), tools=tools)
        return {"ok": True, "tools": len(tools), "protocol": session.protocol_version}

    def list_tools(self, ctx: ConnectionContext) -> list[ToolDef]:
        return [
            ToolDef(
                name=t["name"],
                description=t.get("description") or "",
                parameters=t.get("input_schema") or {"type": "object", "properties": {}},
                side_effects=not t.get("read_only"),
            )
            for t in ctx.config.get("tools") or []
        ]

    def call_tool(self, ctx: ConnectionContext, name: str, args: dict) -> Any:
        known = {t["name"] for t in ctx.config.get("tools") or []}
        if name not in known:
            raise IntegrationError(f"Unknown tool: {name}. Refresh the connection to reload tools.")
        session = self._session(ctx)
        result = session.request("tools/call", {"name": name, "arguments": dict(args or {})}, name=name) or {}
        texts: list[str] = []
        for block in result.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                texts.append(str(block.get("text") or ""))
        text, cut = truncate("\n".join(texts))
        out: dict[str, Any] = {
            "ok": not result.get("isError"),
            "text": text,
            "truncated": cut,
            "untrusted": True,
        }
        if result.get("structuredContent") is not None:
            out["structured"] = result["structuredContent"]
        other = [b.get("type") for b in result.get("content") or [] if isinstance(b, dict) and b.get("type") != "text"]
        if other:
            out["other_content_types"] = other
        return out
