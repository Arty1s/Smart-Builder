"""Custom API connector: any HTTP/JSON API with a base URL and a key.

Optionally imports an OpenAPI 3 / Swagger 2 document (JSON, or YAML when
PyYAML is installed) so each operation becomes its own tool.
"""
from __future__ import annotations

import base64
import json
import re
from typing import Any
from urllib.parse import urljoin, urlsplit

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

AUTH_TYPES = ("none", "bearer", "header", "query", "basic")
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
MAX_ENDPOINTS = 60
_NAME_RE = re.compile(r"[^a-zA-Z0-9_]+")


def http_request(method: str, url: str, **kwargs: Any) -> httpx.Response:
    """Outbound transport seam (tests replace it)."""
    with httpx.Client(timeout=20.0, follow_redirects=False) as client:
        return client.request(method, url, **kwargs)


def _tool_name(raw: str) -> str:
    name = _NAME_RE.sub("_", raw).strip("_").lower()
    return (name or "endpoint")[:64]


def parse_openapi(spec: Any) -> list[dict]:
    """Return [{name, method, path, description, params}] from an OpenAPI doc."""
    if isinstance(spec, str):
        text = spec.strip()
        try:
            spec = json.loads(text)
        except ValueError:
            try:
                import yaml  # type: ignore

                spec = yaml.safe_load(text)
            except Exception as exc:  # pragma: no cover - depends on optional dep
                raise IntegrationError("OpenAPI spec must be valid JSON (or YAML)") from exc
    if not isinstance(spec, dict) or not isinstance(spec.get("paths"), dict):
        raise IntegrationError("OpenAPI spec has no 'paths'")
    endpoints: list[dict] = []
    seen: set[str] = set()
    for path, ops in spec["paths"].items():
        if not isinstance(ops, dict):
            continue
        shared_params = ops.get("parameters") if isinstance(ops.get("parameters"), list) else []
        for method, op in ops.items():
            if method.upper() not in METHODS or not isinstance(op, dict):
                continue
            name = _tool_name(op.get("operationId") or f"{method}_{path}")
            base_name, n = name, 2
            while name in seen:
                name = f"{base_name}_{n}"[:64]
                n += 1
            seen.add(name)
            params = []
            for p in list(shared_params) + list(op.get("parameters") or []):
                if isinstance(p, dict) and p.get("in") in ("path", "query") and p.get("name"):
                    params.append({
                        "name": str(p["name"]),
                        "in": p["in"],
                        "required": bool(p.get("required")) or p.get("in") == "path",
                        "description": str(p.get("description") or "")[:200],
                    })
            desc = op.get("summary") or op.get("description") or f"{method.upper()} {path}"
            endpoints.append({
                "name": name,
                "method": method.upper(),
                "path": str(path),
                "description": str(desc)[:300],
                "params": params,
                "has_body": method.upper() in ("POST", "PUT", "PATCH") and bool(op.get("requestBody") or any(
                    isinstance(p, dict) and p.get("in") == "body" for p in op.get("parameters") or []
                )),
            })
            if len(endpoints) >= MAX_ENDPOINTS:
                return endpoints
    return endpoints


class CustomApiConnector(Connector):
    kind = "custom_api"
    label = "Custom API"
    category = "Developer"
    description = (
        "Connect any REST API with a base URL and a key (Figma, Vercel, Netlify, Cloudflare, "
        "your own backend...). Optionally paste an OpenAPI spec to get one tool per endpoint."
    )
    fields = [
        {"name": "base_url", "label": "Base URL", "type": "text", "required": True,
         "help": "For example https://api.figma.com/v1"},
        {"name": "auth_type", "label": "Authentication", "type": "select", "default": "bearer",
         "options": [
             {"value": "bearer", "label": "Bearer token (Authorization header)"},
             {"value": "header", "label": "API key in a custom header"},
             {"value": "query", "label": "API key in the query string"},
             {"value": "basic", "label": "Username + password (Basic)"},
             {"value": "none", "label": "No authentication"},
         ]},
        {"name": "auth_name", "label": "Header or parameter name", "type": "text",
         "help": "Only for custom header / query keys, e.g. X-Figma-Token or api_key"},
        {"name": "token", "label": "API key / token", "type": "password", "secret": True},
        {"name": "username", "label": "Username (Basic auth)", "type": "text"},
        {"name": "password", "label": "Password (Basic auth)", "type": "password", "secret": True},
        {"name": "openapi_spec", "label": "OpenAPI spec (optional)", "type": "textarea",
         "help": "Paste the API's OpenAPI/Swagger JSON to turn each endpoint into a tool."},
        {"name": "allow_writes", "label": "Allow POST/PUT/PATCH/DELETE", "type": "checkbox",
         "default": False},
    ]

    def split_input(self, data: dict) -> tuple[dict, dict]:
        config, secrets = super().split_input(data)
        spec = config.pop("openapi_spec", None)
        if spec:
            config["endpoints"] = parse_openapi(spec)
        return config, secrets

    def validate(self, config: dict, secrets: dict, *, creating: bool) -> None:
        super().validate(config, secrets, creating=creating)
        auth = config.get("auth_type")
        if auth is not None and auth not in AUTH_TYPES:
            raise IntegrationError(f"auth_type must be one of {', '.join(AUTH_TYPES)}")
        if auth in ("header", "query") and not (config.get("auth_name") or "").strip():
            raise IntegrationError("Enter the header or parameter name for the API key")
        if config.get("base_url") is not None:
            base = str(config["base_url"]).strip()
            parsed = urlsplit(base)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise IntegrationError("Base URL must look like https://api.example.com")

    def setup(self, ctx: ConnectionContext) -> SetupResult:
        base = str(ctx.config.get("base_url") or "").strip().rstrip("/")
        check_outbound_url(base)
        ctx.update_config(base_url=base, auth_type=ctx.config.get("auth_type") or "bearer")
        auth = ctx.config["auth_type"]
        if auth in ("bearer", "header", "query") and not ctx.secrets.get("token"):
            return SetupResult(status="needs_auth", detail="Add the API key or token.")
        if auth == "basic" and not (ctx.config.get("username") and ctx.secrets.get("password")):
            return SetupResult(status="needs_auth", detail="Add the username and password.")
        return SetupResult(status="active")

    # -- requests -----------------------------------------------------------

    def _build(self, ctx: ConnectionContext, method: str, path: str, query: dict | None,
               headers: dict | None) -> tuple[str, dict, dict]:
        base = str(ctx.config.get("base_url") or "").rstrip("/")
        path = str(path or "")
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", path) or path.startswith("//"):
            raise IntegrationError("path must be relative to the base URL")
        url = urljoin(base + "/", path.lstrip("/")) if path else base
        b, u = urlsplit(base), urlsplit(url)
        if (b.scheme, b.netloc) != (u.scheme, u.netloc) or not u.path.startswith(b.path.rstrip("/")):
            raise IntegrationError("path must stay under the base URL")
        check_outbound_url(url)
        params = {str(k): v for k, v in (query or {}).items() if v is not None}
        hdrs = {"Accept": "application/json", "User-Agent": "Smart-Builder-Integrations/1.0"}
        for k, v in (headers or {}).items():
            if str(k).lower() in ("authorization", "cookie", "host"):
                continue
            hdrs[str(k)] = str(v)
        auth = ctx.config.get("auth_type") or "bearer"
        token = ctx.secrets.get("token") or ""
        name = (ctx.config.get("auth_name") or "").strip()
        if auth == "bearer" and token:
            hdrs["Authorization"] = f"Bearer {token}"
        elif auth == "header" and token and name:
            hdrs[name] = token
        elif auth == "query" and token and name:
            params[name] = token
        elif auth == "basic":
            raw = f"{ctx.config.get('username') or ''}:{ctx.secrets.get('password') or ''}".encode()
            hdrs["Authorization"] = "Basic " + base64.b64encode(raw).decode()
        return url, params, hdrs

    def request(self, ctx: ConnectionContext, method: str, path: str = "", *, query: dict | None = None,
                body: Any = None, headers: dict | None = None) -> dict:
        method = str(method or "GET").upper()
        if method not in METHODS:
            raise IntegrationError(f"Unsupported method {method}")
        if method != "GET" and not ctx.config.get("allow_writes"):
            raise IntegrationError(
                "This connection is read-only. Turn on 'Allow POST/PUT/PATCH/DELETE' to send writes."
            )
        url, params, hdrs = self._build(ctx, method, path, query, headers)
        kwargs: dict[str, Any] = {"params": params, "headers": hdrs}
        if body is not None and method != "GET":
            if isinstance(body, (dict, list)):
                kwargs["json"] = body
            else:
                kwargs["content"] = str(body)
        try:
            resp = http_request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Request failed: {type(exc).__name__}") from exc
        ctype = resp.headers.get("content-type", "")
        text, cut = truncate(resp.text or "")
        data: Any = None
        if "json" in ctype and not cut:
            try:
                data = resp.json()
            except ValueError:
                data = None
        out: dict[str, Any] = {
            "status_code": resp.status_code,
            "ok": 200 <= resp.status_code < 300,
            "content_type": ctype,
            "untrusted": True,
            "truncated": cut,
        }
        if data is not None:
            out["json"] = data
        else:
            out["text"] = text
        if resp.status_code in (301, 302, 303, 307, 308):
            out["location"] = resp.headers.get("location")
        return out

    def test(self, ctx: ConnectionContext) -> dict:
        probe = ""
        for ep in ctx.config.get("endpoints") or []:
            if ep.get("method") == "GET" and "{" not in ep.get("path", ""):
                probe = ep["path"]
                break
        result = self.request(ctx, "GET", probe)
        ok = result["status_code"] < 500 and result["status_code"] not in (401, 403)
        return {"ok": ok, "status_code": result["status_code"], "path": probe or "/"}

    # -- tools ---------------------------------------------------------------

    def list_tools(self, ctx: ConnectionContext) -> list[ToolDef]:
        writes = bool(ctx.config.get("allow_writes"))
        tools = [
            ToolDef(
                name="request",
                description=(
                    f"Call {ctx.config.get('base_url')} with any path. "
                    + ("GET, POST, PUT, PATCH or DELETE." if writes else "GET only (read-only connection).")
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "method": {"type": "string", "enum": list(METHODS) if writes else ["GET"]},
                        "path": {"type": "string", "description": "Path under the base URL, e.g. /me"},
                        "query": {"type": "object", "description": "Query string parameters"},
                        "body": {"description": "JSON body for writes"},
                    },
                    "required": ["path"],
                },
                side_effects=writes,
            )
        ]
        for ep in ctx.config.get("endpoints") or []:
            if ep.get("method") != "GET" and not writes:
                continue
            props: dict[str, Any] = {}
            required: list[str] = []
            for p in ep.get("params") or []:
                props[p["name"]] = {"type": "string", "description": p.get("description") or p["in"]}
                if p.get("required"):
                    required.append(p["name"])
            if ep.get("has_body"):
                props["body"] = {"description": "JSON request body"}
            tools.append(ToolDef(
                name=ep["name"],
                description=f"{ep['method']} {ep['path']}: {ep.get('description') or ''}".strip(),
                parameters={"type": "object", "properties": props, "required": required},
                side_effects=ep.get("method") != "GET",
            ))
        return tools

    def call_tool(self, ctx: ConnectionContext, name: str, args: dict) -> Any:
        args = dict(args or {})
        if name == "request":
            return self.request(ctx, args.get("method") or "GET", args.get("path") or "",
                                query=args.get("query"), body=args.get("body"))
        for ep in ctx.config.get("endpoints") or []:
            if ep.get("name") != name:
                continue
            path = ep["path"]
            query: dict[str, Any] = {}
            for p in ep.get("params") or []:
                value = args.get(p["name"])
                if value is None:
                    if p.get("required"):
                        raise IntegrationError(f"{p['name']} is required")
                    continue
                if p["in"] == "path":
                    from urllib.parse import quote

                    path = path.replace("{" + p["name"] + "}", quote(str(value), safe=""))
                else:
                    query[p["name"]] = value
            return self.request(ctx, ep["method"], path, query=query, body=args.get("body"))
        return super().call_tool(ctx, name, args)
