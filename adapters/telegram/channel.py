"""Synchronous Telegram `Channel` (used by send_reminders, which runs outside the bot's event loop)."""

from datetime import datetime
from typing import Any

import httpx

from core.messages import OutgoingMessage
from core.models import ChannelIdentity

from .rendering import inline_keyboard_json, to_html

API = "https://api.telegram.org"


class TelegramError(RuntimeError):
    pass


class TelegramChannel:
    def __init__(self, token: str, client: httpx.Client | None = None) -> None:
        self._url = f"{API}/bot{token}/sendMessage"
        self._client = client or httpx.Client(timeout=15)

    def send(self, identity: ChannelIdentity, message: OutgoingMessage) -> None:
        payload: dict[str, Any] = {
            "chat_id": identity.channel_user_id,  # private chat id == user id
            "text": to_html(message.text),
            "parse_mode": "HTML",
        }
        if message.buttons:
            payload["reply_markup"] = inline_keyboard_json(message.buttons)
        response = self._client.post(self._url, json=payload)
        data = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        if response.status_code != 200 or not data.get("ok"):
            # never include the URL: it contains the bot token
            raise TelegramError(f"sendMessage failed ({response.status_code}): {data.get('description', '')}")

    def can_message_now(self, identity: ChannelIdentity, last_message_at: datetime | None) -> bool:
        return True  # Telegram has no messaging window
