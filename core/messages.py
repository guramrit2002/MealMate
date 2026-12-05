"""Channel-agnostic message types. Adapters convert platform payloads to and from these."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class IncomingMessage:
    channel: str  # "telegram" | "whatsapp" | "sim"
    channel_user_id: str
    message_id: str  # used for dedup
    received_at: datetime  # timezone-aware
    text: str | None = None
    image_bytes: bytes | None = None
    button_value: str | None = None
    display_name: str | None = None

    def __post_init__(self) -> None:
        if self.received_at.tzinfo is None:
            raise ValueError("IncomingMessage.received_at must be timezone-aware")

    def __repr__(self) -> str:  # never dump image bytes into logs
        size = len(self.image_bytes) if self.image_bytes else 0
        return (
            f"IncomingMessage(channel={self.channel!r}, user={self.channel_user_id!r}, "
            f"id={self.message_id!r}, text={self.text!r}, button={self.button_value!r}, image={size}B)"
        )


@dataclass
class Button:
    label: str
    value: str


@dataclass
class OutgoingMessage:
    text: str  # core markup: *bold*, _italic_, "• " bullets — adapters convert
    buttons: list[Button] = field(default_factory=list)
