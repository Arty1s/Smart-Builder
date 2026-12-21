# Integrations (connectors)

Users connect outside services in **Settings > Integrations**. Each connection
is stored in `integration_connections`; secrets (tokens, keys, webhook secrets)
are Fernet-encrypted with `CREDENTIALS_KEY` and never returned by the API.

| Kind | What it does | What the user provides |
|---|---|---|
| `telegram` | Chat with Smart-Builder from Telegram; `send_message` tool | A bot token from @BotFather |
| `custom_api` | Call any REST API; optional OpenAPI import (one tool per endpoint) | Base URL + auth (bearer, header, query, basic, none) |
| `mcp` | Use any remote MCP server's tools (Streamable HTTP) | Server URL + optional token/header |

GitHub, Discord, Google and Slack are listed as "coming soon" in the catalog.

## API

All routes need the normal session except the webhook.

- `GET /integrations/catalog`: connectors and their form fields
- `GET /integrations`, `POST /integrations` `{kind, name, data}`
- `GET|PATCH|DELETE /integrations/{id}`, `POST /integrations/{id}/reconnect`, `POST /integrations/{id}/test`
- `GET /integrations/{id}/tools`, `POST /integrations/{id}/tools/{tool}` `{arguments}`
- `POST /integrations/hooks/telegram/{webhook_id}`: Telegram updates (no session)

`app.services.integrations.service.tools_for_user()` returns every tool of a
user's ready connections, named `<kind>_<id>__<tool>`, with `side_effects` set
for tools that change things. This is the hook for the agent runtime.

## Telegram

1. Connect: we call `getMe`, then `setWebhook` with a random `secret_token`
   (checked on every update via `X-Telegram-Bot-Api-Secret-Token`).
2. The bot is **private**: a chat must send `/link <code>` (shown in Settings)
   before the bot answers it.
3. A message from a linked chat starts an execution as the bot owner, inside a
   conversation per chat. The worker (`worker.py`) calls
   `deliver_pending_replies()` each loop and sends the final output back
   (split into 4,000-character messages). Approval waits and 2-hour timeouts
   are reported to the chat.

Webhooks need a public URL: `PUBLIC_API_URL`, or `https://<DOMAIN>/api` when
`DOMAIN` is set (production). Without one the connection is "send-only".

## Custom API safety

- Every URL passes the same SSRF guard as `web_fetch` (no private, loopback or
  link-local addresses); redirects are not followed.
- Paths must stay under the base URL (absolute URLs, `//host` and `..` escapes
  are rejected).
- Connections are **read-only** (GET) unless "Allow POST/PUT/PATCH/DELETE" is on.
- Responses are marked `untrusted` and truncated at 20,000 characters.

## MCP

The client first tries the classic `initialize` handshake (protocol
2025-11-25, `Mcp-Session-Id`), and falls back to the stateless 2026-07-28
revision (`server/discover`, `_meta` protocol fields, `Mcp-Method` header).
JSON and SSE responses are both handled. Tools are cached on the connection;
use **Refresh** to reload them. Servers that need OAuth sign-in show
"Needs sign-in"; OAuth for MCP is planned.

## Next steps

- Let agents call these tools during executions (function-calling loop in the
  orchestrator, with approval for `side_effects` tools).
- OAuth sign-in for MCP servers; GitHub App; Discord interactions endpoint;
  Google (`drive.file`, Calendar).
