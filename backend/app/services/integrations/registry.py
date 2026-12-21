from __future__ import annotations

from .base import Connector, IntegrationError
from .custom_api import CustomApiConnector
from .mcp import McpConnector
from .telegram import TelegramConnector

CONNECTORS: dict[str, Connector] = {
    c.kind: c for c in (TelegramConnector(), CustomApiConnector(), McpConnector())
}

# Shown in the catalog as "coming soon" with what they need, so the UI can say
# why they aren't connectable yet.
PLANNED: list[dict] = [
    {"kind": "github", "label": "GitHub", "category": "Developer",
     "description": "Let agents read repos, commit code and open pull requests.",
     "needs": "A GitHub App registered for Smart-Builder."},
    {"kind": "discord", "label": "Discord bot", "category": "Messaging",
     "description": "Use Smart-Builder from Discord with slash commands.",
     "needs": "A Discord application (ID, public key and bot token)."},
    {"kind": "google", "label": "Google Drive & Calendar", "category": "Productivity",
     "description": "Create and edit Docs and Sheets, read your calendar.",
     "needs": "A Google Cloud OAuth client."},
    {"kind": "slack", "label": "Slack", "category": "Messaging",
     "description": "Chat with Smart-Builder and get notifications in Slack.",
     "needs": "A Slack app."},
]


def get_connector(kind: str) -> Connector:
    connector = CONNECTORS.get(str(kind or ""))
    if connector is None:
        raise IntegrationError(f"Unknown integration type: {kind}")
    return connector
