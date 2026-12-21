"""Shared building blocks for integration connectors.

A connector turns one outside service (Telegram, a REST API, an MCP server...)
into a set of *tools* plus, optionally, an inbound webhook. Connectors never
touch the database directly: they receive a :class:`ConnectionContext` with the
decrypted secrets and the non-secret config, and report changes back through it.
"""
from __future__ import annotations

import ipaddress
import os
import socket
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urlsplit


class IntegrationError(Exception):
    """A user-facing problem with a connection (bad token, unreachable server...)."""

    def __init__(self, message: str, *, status: str = "error") -> None:
        super().__init__(message)
        self.status = status


@dataclass
class ToolDef:
    name: str
    description: str
    parameters: dict = field(default_factory=lambda: {"type": "object", "properties": {}})
    # True when calling it changes something outside Smart-Builder (sends a
    # message, writes data). Agents must get approval before using these.
    side_effects: bool = False

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
            "side_effects": self.side_effects,
        }


@dataclass
class ConnectionContext:
    connection_id: int | None
    organization_id: int
    user_id: int
    name: str
    config: dict
    secrets: dict
    webhook_id: str
    # Set by connectors to persist changes after a call.
    config_changed: bool = False
    secrets_changed: bool = False

    def update_config(self, **values: Any) -> None:
        self.config.update(values)
        self.config_changed = True

    def update_secrets(self, **values: Any) -> None:
        self.secrets.update(values)
        self.secrets_changed = True


@dataclass
class SetupResult:
    status: str  # active | needs_public_url | needs_auth | error
    detail: Optional[str] = None


@dataclass
class WebhookResult:
    status_code: int = 200
    body: dict = field(default_factory=lambda: {"ok": True})
    # Work the service layer should do with DB access, e.g.
    # {"type": "run_prompt", "chat_id": "...", "text": "..."}.
    actions: list[dict] = field(default_factory=list)


class Connector:
    """Base class; subclasses override what they support."""

    kind: str = ""
    label: str = ""
    category: str = ""
    description: str = ""
    # Field specs the UI renders: {name, label, type(text|password|select|textarea|checkbox),
    # required, help, options, secret}
    fields: list[dict] = []
    supports_webhook: bool = False

    def split_input(self, data: dict) -> tuple[dict, dict]:
        """Split a create/update form into (config, secrets) using ``fields``."""
        config: dict = {}
        secrets: dict = {}
        for spec in self.fields:
            name = spec["name"]
            if name not in data:
                continue
            value = data[name]
            if spec.get("secret"):
                if value not in (None, ""):
                    secrets[name] = value
            else:
                config[name] = value
        return config, secrets

    def validate(self, config: dict, secrets: dict, *, creating: bool) -> None:
        for spec in self.fields:
            if not spec.get("required"):
                continue
            name = spec["name"]
            store = secrets if spec.get("secret") else config
            if creating and store.get(name) in (None, ""):
                raise IntegrationError(f"{spec.get('label', name)} is required")

    def setup(self, ctx: ConnectionContext) -> SetupResult:
        return SetupResult(status="active")

    def teardown(self, ctx: ConnectionContext) -> None:
        return None

    def test(self, ctx: ConnectionContext) -> dict:
        return {"ok": True}

    def list_tools(self, ctx: ConnectionContext) -> list[ToolDef]:
        return []

    def call_tool(self, ctx: ConnectionContext, name: str, args: dict) -> Any:
        raise IntegrationError(f"Unknown tool: {name}")

    def handle_webhook(self, ctx: ConnectionContext, headers: dict, body: Any) -> WebhookResult:
        return WebhookResult(status_code=404, body={"ok": False})

    def public_config(self, config: dict) -> dict:
        return dict(config)

    def catalog_entry(self) -> dict:
        return {
            "kind": self.kind,
            "label": self.label,
            "category": self.category,
            "description": self.description,
            "fields": [dict(f) for f in self.fields],
            "available": True,
        }


# ---------------------------------------------------------------------------
# Public URL + outbound URL safety
# ---------------------------------------------------------------------------


def public_api_url() -> str | None:
    """Base URL where outside services can reach this API (for webhooks).

    ``PUBLIC_API_URL`` wins; otherwise production derives it from ``DOMAIN``
    (Caddy serves the API at ``https://<domain>/api``). Returns None when the
    API is not publicly reachable (local dev), so webhooks are skipped.
    """
    explicit = (os.getenv("PUBLIC_API_URL") or "").strip().rstrip("/")
    if explicit:
        return explicit
    domain = (os.getenv("DOMAIN") or "").strip().strip("/")
    if domain and domain not in ("localhost",) and "." in domain:
        return f"https://{domain}/api"
    return None


def _ip_blocked(ip: Any) -> bool:
    from app.services.tools_registry import ToolRegistry

    return ToolRegistry._ip_blocked(ip)


def check_outbound_url(url: str) -> str:
    """SSRF guard for user-supplied URLs (same rules as the web_fetch tool)."""
    try:
        parsed = urlsplit(str(url))
    except ValueError as exc:
        raise IntegrationError(f"Invalid URL: {exc}") from exc
    if parsed.scheme.lower() not in ("http", "https"):
        raise IntegrationError("URL must start with https:// or http://")
    host = parsed.hostname
    if not host:
        raise IntegrationError("URL has no host")
    host_l = host.lower().rstrip(".")
    if host_l == "localhost" or host_l.endswith(".local") or ("." not in host_l and ":" not in host_l):
        raise IntegrationError(f"Blocked host: {host}")
    try:
        infos = socket.getaddrinfo(host, parsed.port or None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise IntegrationError(f"Could not resolve {host}") from exc
    if not infos:
        raise IntegrationError(f"Could not resolve {host}")
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError as exc:
            raise IntegrationError("Unparseable address") from exc
        if _ip_blocked(ip):
            raise IntegrationError(f"Private or local addresses are not allowed ({host})")
    return str(url)


def truncate(text: str, limit: int = 20_000) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True
