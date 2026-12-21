"""Telegram bot connector.

The user creates a bot with @BotFather and pastes its token. We register a
webhook (with a random ``secret_token`` Telegram echoes back in the
``X-Telegram-Bot-Api-Secret-Token`` header) so messages reach Smart-Builder.

The bot is private by default: a chat must send ``/link <code>`` (code shown in
Settings) before the bot answers it, so strangers who find the bot can't spend
the owner's budget.
"""
from __future__ import annotations

import hmac
import secrets as _secrets
from typing import Any

import httpx

from .base import (
    ConnectionContext,
    Connector,
    IntegrationError,
    SetupResult,
    ToolDef,
    WebhookResult,
    public_api_url,
)

API_BASE = "https://api.telegram.org"
MAX_MESSAGE = 4000  # Telegram's hard limit is 4096 characters


def telegram_request(token: str, method: str, payload: dict | None = None, *, timeout: float = 15.0) -> Any:
    """Call the Bot API. Module-level seam so tests can replace it."""
    try:
        resp = httpx.post(f"{API_BASE}/bot{token}/{method}", json=payload or {}, timeout=timeout)
    except httpx.HTTPError as exc:
        raise IntegrationError(f"Could not reach Telegram: {type(exc).__name__}") from exc
    try:
        data = resp.json()
    except ValueError as exc:
        raise IntegrationError(f"Telegram returned HTTP {resp.status_code}") from exc
    if not data.get("ok"):
        desc = data.get("description") or f"HTTP {resp.status_code}"
        status = "error"
        if resp.status_code == 401 or "Unauthorized" in str(desc):
            desc = "Telegram rejected the bot token. Copy it again from @BotFather."
            status = "needs_auth"
        raise IntegrationError(str(desc), status=status)
    return data.get("result")


def split_message(text: str, limit: int = MAX_MESSAGE) -> list[str]:
    text = text or ""
    if not text.strip():
        return ["(empty reply)"]
    parts: list[str] = []
    while text:
        if len(text) <= limit:
            parts.append(text)
            break
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return parts


class TelegramConnector(Connector):
    kind = "telegram"
    label = "Telegram bot"
    category = "Messaging"
    description = (
        "Chat with Smart-Builder from Telegram, or let agents send messages. "
        "Create a bot with @BotFather and paste its token."
    )
    supports_webhook = True
    fields = [
        {
            "name": "bot_token",
            "label": "Bot token",
            "type": "password",
            "required": True,
            "secret": True,
            "help": "In Telegram, message @BotFather, send /newbot, and copy the token it gives you.",
        },
        {
            "name": "reply_mode",
            "label": "When someone messages the bot",
            "type": "select",
            "options": [
                {"value": "chat", "label": "Answer with Smart-Builder"},
                {"value": "off", "label": "Do nothing (send-only bot)"},
            ],
            "default": "chat",
        },
    ]

    # -- lifecycle ---------------------------------------------------------

    def validate(self, config: dict, secrets: dict, *, creating: bool) -> None:
        super().validate(config, secrets, creating=creating)
        mode = config.get("reply_mode")
        if mode is not None and mode not in ("chat", "off"):
            raise IntegrationError("reply_mode must be 'chat' or 'off'")

    def setup(self, ctx: ConnectionContext) -> SetupResult:
        token = ctx.secrets.get("bot_token")
        if not token:
            raise IntegrationError("Bot token is required", status="needs_auth")
        me = telegram_request(token, "getMe")
        updates: dict[str, Any] = {
            "bot_id": me.get("id"),
            "bot_username": me.get("username"),
            "reply_mode": ctx.config.get("reply_mode") or "chat",
            "allowed_chats": list(ctx.config.get("allowed_chats") or []),
        }
        if not ctx.secrets.get("webhook_secret"):
            ctx.update_secrets(webhook_secret=_secrets.token_urlsafe(32))
        if not ctx.config.get("link_code"):
            updates["link_code"] = _secrets.token_hex(4)
        ctx.update_config(**updates)

        base = public_api_url()
        if not base:
            ctx.update_config(webhook_url=None)
            return SetupResult(
                status="needs_public_url",
                detail=(
                    "Bot token works, but this server has no public URL, so Telegram can't deliver "
                    "messages yet. Set PUBLIC_API_URL (or DOMAIN) and reconnect. Sending still works."
                ),
            )
        url = f"{base}/integrations/hooks/telegram/{ctx.webhook_id}"
        telegram_request(
            token,
            "setWebhook",
            {
                "url": url,
                "secret_token": ctx.secrets["webhook_secret"],
                "allowed_updates": ["message"],
                "drop_pending_updates": True,
            },
        )
        ctx.update_config(webhook_url=url)
        return SetupResult(status="active")

    def teardown(self, ctx: ConnectionContext) -> None:
        token = ctx.secrets.get("bot_token")
        if token and ctx.config.get("webhook_url"):
            try:
                telegram_request(token, "deleteWebhook", {"drop_pending_updates": True})
            except IntegrationError:
                pass

    def test(self, ctx: ConnectionContext) -> dict:
        token = ctx.secrets.get("bot_token") or ""
        me = telegram_request(token, "getMe")
        info: dict[str, Any] = {"ok": True, "bot_username": me.get("username")}
        try:
            wh = telegram_request(token, "getWebhookInfo") or {}
            info["webhook_set"] = bool(wh.get("url"))
            info["pending_updates"] = wh.get("pending_update_count", 0)
            if wh.get("last_error_message"):
                info["last_webhook_error"] = wh.get("last_error_message")
        except IntegrationError:
            pass
        return info

    def public_config(self, config: dict) -> dict:
        out = dict(config)
        username = out.get("bot_username")
        if username:
            out["bot_link"] = f"https://t.me/{username}"
        return out

    # -- tools ---------------------------------------------------------------

    def list_tools(self, ctx: ConnectionContext) -> list[ToolDef]:
        return [
            ToolDef(
                name="send_message",
                description=(
                    "Send a text message from the Telegram bot to a linked chat. "
                    "chat_id defaults to the first linked chat."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Message text"},
                        "chat_id": {"type": "string", "description": "Linked chat id (optional)"},
                    },
                    "required": ["text"],
                },
                side_effects=True,
            ),
            ToolDef(
                name="list_chats",
                description="List the chats linked to this bot.",
            ),
        ]

    def _allowed_ids(self, ctx: ConnectionContext) -> list[str]:
        return [str(c.get("id")) for c in (ctx.config.get("allowed_chats") or []) if c.get("id") is not None]

    def send_text(self, ctx: ConnectionContext, chat_id: str, text: str) -> list[int]:
        token = ctx.secrets.get("bot_token") or ""
        ids: list[int] = []
        for part in split_message(text):
            msg = telegram_request(token, "sendMessage", {"chat_id": chat_id, "text": part})
            if isinstance(msg, dict) and msg.get("message_id") is not None:
                ids.append(msg["message_id"])
        return ids

    def call_tool(self, ctx: ConnectionContext, name: str, args: dict) -> Any:
        if name == "list_chats":
            return {"chats": list(ctx.config.get("allowed_chats") or [])}
        if name == "send_message":
            text = str(args.get("text") or "").strip()
            if not text:
                raise IntegrationError("text is required")
            allowed = self._allowed_ids(ctx)
            chat_id = str(args.get("chat_id") or (allowed[0] if allowed else ""))
            if not chat_id:
                raise IntegrationError(
                    "No linked chats yet. Send /link <code> to the bot from Telegram first."
                )
            if chat_id not in allowed:
                raise IntegrationError("That chat isn't linked to this bot")
            ids = self.send_text(ctx, chat_id, text)
            return {"sent": True, "chat_id": chat_id, "message_ids": ids}
        return super().call_tool(ctx, name, args)

    # -- inbound ---------------------------------------------------------------

    def handle_webhook(self, ctx: ConnectionContext, headers: dict, body: Any) -> WebhookResult:
        expected = ctx.secrets.get("webhook_secret") or ""
        got = ""
        for k, v in headers.items():
            if k.lower() == "x-telegram-bot-api-secret-token":
                got = v or ""
        if not expected or not hmac.compare_digest(str(got), str(expected)):
            return WebhookResult(status_code=401, body={"ok": False})

        message = (body or {}).get("message") if isinstance(body, dict) else None
        if not isinstance(message, dict):
            return WebhookResult()  # ignore other update types
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        text = (message.get("text") or "").strip()
        if chat_id is None or not text:
            return WebhookResult()
        chat_id_s = str(chat_id)
        sender = message.get("from") or {}
        if sender.get("is_bot"):
            return WebhookResult()

        command, _, arg = text.partition(" ")
        command = command.split("@", 1)[0].lower()
        allowed = self._allowed_ids(ctx)

        if command in ("/link", "/start") and arg.strip():
            code = ctx.config.get("link_code") or ""
            if code and hmac.compare_digest(arg.strip().lower(), str(code).lower()):
                if chat_id_s not in allowed:
                    title = chat.get("title") or " ".join(
                        x for x in (chat.get("first_name"), chat.get("last_name")) if x
                    ) or chat.get("username") or chat_id_s
                    chats = list(ctx.config.get("allowed_chats") or [])
                    chats.append({"id": chat_id_s, "title": str(title)[:120], "type": chat.get("type")})
                    ctx.update_config(allowed_chats=chats)
                return WebhookResult(actions=[{
                    "type": "reply", "chat_id": chat_id_s,
                    "text": "Linked to Smart-Builder. Send me a message and I'll get to work.",
                }])
            return WebhookResult(actions=[{
                "type": "reply", "chat_id": chat_id_s, "text": "That link code doesn't match.",
            }])

        if chat_id_s not in allowed:
            return WebhookResult(actions=[{
                "type": "reply", "chat_id": chat_id_s,
                "text": "This bot is private. Its owner can link this chat from Smart-Builder Settings > Integrations.",
            }])

        if command in ("/start", "/help"):
            return WebhookResult(actions=[{
                "type": "reply", "chat_id": chat_id_s,
                "text": "Send me any request and Smart-Builder will work on it and reply here.",
            }])

        if (ctx.config.get("reply_mode") or "chat") != "chat":
            return WebhookResult()
        return WebhookResult(actions=[{
            "type": "run_prompt",
            "chat_id": chat_id_s,
            "text": text,
            "message_id": message.get("message_id"),
        }])
