"""Terminal channel for development: chat with the engine from stdin/stdout."""

import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

from django.utils import timezone

from core.messages import Button, IncomingMessage, OutgoingMessage
from core.models import ChannelIdentity

CHANNEL = "sim"
Handler = Callable[[IncomingMessage], list[OutgoingMessage]]

_BOLD = re.compile(r"\*(.+?)\*")
_ITALIC = re.compile(r"(?<!\w)_(.+?)_(?!\w)")


def render(message: OutgoingMessage, color: bool = False) -> str:
    text = message.text
    if color:
        text = _BOLD.sub("\033[1m\\1\033[0m", text)
        text = _ITALIC.sub("\033[3m\\1\033[0m", text)
    lines = [text]
    if message.buttons:
        lines.append("  ".join(f"[{i}] {b.label}" for i, b in enumerate(message.buttons, 1)))
    return "\n".join(lines)


class SimulatorChannel:
    """`Channel` port implementation that prints to a stream (used for reminders in dev)."""

    def __init__(self, write: Callable[[str], None] = print, color: bool = False) -> None:
        self.write = write
        self.color = color

    def send(self, identity: ChannelIdentity, message: OutgoingMessage) -> None:
        self.write(render(message, self.color))

    def can_message_now(self, identity: ChannelIdentity, last_message_at: datetime | None) -> bool:
        return True


class SimulatorSession:
    """Turns typed lines into IncomingMessages.

    - plain text → text message
    - a number while buttons are shown → presses that button
    - `/photo path.jpg [caption]` → image message
    """

    def __init__(self, handler: Handler, user_id: str = "sim-user") -> None:
        self.handler = handler
        self.user_id = user_id
        self.buttons: list[Button] = []

    def send_line(self, line: str) -> list[OutgoingMessage]:
        msg = self._to_message(line.strip())
        replies = self.handler(msg)
        if replies:
            self.buttons = replies[-1].buttons
        return replies

    def _to_message(self, line: str) -> IncomingMessage:
        base = dict(
            channel=CHANNEL,
            channel_user_id=self.user_id,
            message_id=uuid.uuid4().hex,
            received_at=timezone.now(),
            display_name=self.user_id,
        )
        if line.startswith("/photo "):
            path, _, caption = line[len("/photo "):].strip().partition(" ")
            image = Path(path).expanduser().read_bytes()
            return IncomingMessage(**base, image_bytes=image, text=caption or None)
        if line.isdigit() and 1 <= int(line) <= len(self.buttons):
            return IncomingMessage(**base, button_value=self.buttons[int(line) - 1].value)
        return IncomingMessage(**base, text=line)
