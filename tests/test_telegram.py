import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from telegram import CallbackQuery, Chat, Document, Message, PhotoSize, Update
from telegram import User as TgUser

from adapters.telegram.bot import TelegramBot, reply_markup, to_incoming
from adapters.telegram.channel import TelegramChannel, TelegramError
from adapters.telegram.rendering import inline_keyboard_json, keyboard_rows, to_html
from core.commands import HELP_TEXT
from core.messages import Button, IncomingMessage, OutgoingMessage
from core.models import ChannelIdentity

WHEN = datetime(2026, 12, 5, 7, 30, tzinfo=UTC)
TG_USER = TgUser(id=111, first_name="Asha", is_bot=False)
PRIVATE = Chat(id=111, type="private")


def update(**message_kw: Any) -> Update:
    chat = message_kw.pop("chat", PRIVATE)
    return Update(1, message=Message(message_id=7, date=WHEN, chat=chat, from_user=TG_USER, **message_kw))


def button_update(data: str) -> Update:
    message = Message(message_id=7, date=WHEN, chat=PRIVATE, from_user=TG_USER, text="q")
    return Update(2, callback_query=CallbackQuery("cbq-1", TG_USER, "inst", message=message, data=data))


async def fake_download(file_id: str) -> bytes:
    return f"bytes-of-{file_id}".encode()


def convert(u: Update) -> IncomingMessage | None:
    return asyncio.run(to_incoming(u, fake_download))


# --- rendering ---------------------------------------------------------------

def test_html_conversion_and_escaping() -> None:
    assert to_html("*Rajma* · 7/10 <script> & _nice_") == "<b>Rajma</b> · 7/10 &lt;script&gt; &amp; <i>nice</i>"
    assert to_html("e.g. `26, 175cm, 72kg`") == "e.g. <code>26, 175cm, 72kg</code>"
    assert to_html("snake_case_word stays") == "snake_case_word stays"


def test_help_text_renders_balanced_tags() -> None:
    out = to_html(HELP_TEXT)
    for tag in ("b", "i"):
        assert out.count(f"<{tag}>") == out.count(f"</{tag}>") > 0
    assert "*" not in out


def test_keyboard_rows() -> None:
    short = [Button(x, x.lower()) for x in ("Veg", "Eggetarian", "Non-veg", "Vegan", "Jain")]
    assert [[b.label for b in r] for r in keyboard_rows(short)] == [["Veg", "Eggetarian", "Non-veg"], ["Vegan", "Jain"]]
    long = [Button("Yes, delete everything", "delete_yes"), Button("Cancel", "delete_no")]
    assert [[b.label for b in r] for r in keyboard_rows(long)] == [["Yes, delete everything"], ["Cancel"]]


def test_inline_keyboard_json() -> None:
    assert inline_keyboard_json([Button("Yes", "yes")]) == {"inline_keyboard": [[{"text": "Yes", "callback_data": "yes"}]]}


def test_reply_markup() -> None:
    assert reply_markup(OutgoingMessage("hi")) is None
    markup = reply_markup(OutgoingMessage("q", [Button("Low", "low"), Button("High", "high")]))
    assert markup is not None
    assert [[b.callback_data for b in row] for row in markup.inline_keyboard] == [["low", "high"]]


# --- update → IncomingMessage ------------------------------------------------

def test_text_message() -> None:
    msg = convert(update(text="today"))
    assert msg is not None
    assert (msg.channel, msg.channel_user_id, msg.message_id, msg.text) == ("telegram", "111", "111:7", "today")
    assert msg.received_at == WHEN
    assert msg.display_name == "Asha"


def test_photo_uses_largest_size_and_caption() -> None:
    photos = [PhotoSize("small", "u1", 90, 90), PhotoSize("big", "u2", 1280, 960), PhotoSize("mid", "u3", 320, 240)]
    msg = convert(update(photo=photos, caption="lunch"))
    assert msg is not None
    assert msg.image_bytes == b"bytes-of-big"
    assert msg.text == "lunch"


def test_image_sent_as_file() -> None:
    doc = Document("doc1", "ud1", mime_type="image/jpeg")
    msg = convert(update(document=doc))
    assert msg is not None and msg.image_bytes == b"bytes-of-doc1"


def test_non_image_document_ignored() -> None:
    assert convert(update(document=Document("doc1", "ud1", mime_type="application/pdf"))) is None


def test_group_chats_ignored() -> None:
    assert convert(update(text="hi", chat=Chat(id=-5, type="group"))) is None


def test_button_press() -> None:
    msg = convert(button_update("veg"))
    assert msg is not None
    assert (msg.button_value, msg.message_id, msg.channel_user_id) == ("veg", "cb:cbq-1", "111")
    assert msg.received_at.tzinfo is not None


# --- full update → engine → reply path ---------------------------------------

class FakeBot:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.actions: list[str] = []

    async def send_message(self, chat_id: int, text: str, **kw: Any) -> None:
        self.sent.append(dict(chat_id=chat_id, text=text, **kw))

    async def send_chat_action(self, chat_id: int, action: str) -> None:
        self.actions.append(action)

    async def get_file(self, file_id: str) -> Any:
        async def download_as_bytearray() -> bytearray:
            return bytearray(b"img")

        return SimpleNamespace(download_as_bytearray=download_as_bytearray)


def run_bot(u: Update, replies: list[OutgoingMessage]) -> tuple[FakeBot, list[IncomingMessage]]:
    received: list[IncomingMessage] = []

    def handler(msg: IncomingMessage) -> list[OutgoingMessage]:
        received.append(msg)
        return replies

    bot = FakeBot()
    asyncio.run(TelegramBot(handler).on_update(u, SimpleNamespace(bot=bot)))  # type: ignore[arg-type]
    return bot, received


def test_replies_sent_as_html_with_buttons() -> None:
    bot, received = run_bot(update(text="hi"), [OutgoingMessage("*Hi*"), OutgoingMessage("Pick", [Button("A", "a")])])
    assert received[0].text == "hi"
    assert [m["text"] for m in bot.sent] == ["<b>Hi</b>", "Pick"]
    assert bot.sent[0]["parse_mode"] == "HTML" and bot.sent[0]["reply_markup"] is None
    assert bot.sent[1]["reply_markup"].inline_keyboard[0][0].callback_data == "a"
    assert bot.sent[0]["chat_id"] == 111


def test_photo_shows_typing_and_downloads() -> None:
    bot, received = run_bot(update(photo=[PhotoSize("p", "u", 100, 100)]), [OutgoingMessage("ok")])
    assert bot.actions == ["typing"]
    assert received[0].image_bytes == b"img"


# --- sync channel (reminders) ------------------------------------------------

def channel_with(status: int, body: dict[str, Any], seen: list[httpx.Request]) -> TelegramChannel:
    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    return TelegramChannel("TOKEN", client=httpx.Client(transport=httpx.MockTransport(respond)))


def test_channel_send_payload() -> None:
    seen: list[httpx.Request] = []
    identity = ChannelIdentity(channel="telegram", channel_user_id="111")
    channel_with(200, {"ok": True}, seen).send(identity, OutgoingMessage("*Lunch* time?", [Button("Off", "reminders off")]))
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/botTOKEN/sendMessage"
    assert body["chat_id"] == "111"
    assert body["text"] == "<b>Lunch</b> time?"
    assert body["parse_mode"] == "HTML"
    assert body["reply_markup"] == {"inline_keyboard": [[{"text": "Off", "callback_data": "reminders off"}]]}


def test_channel_send_failure_raises_without_token() -> None:
    identity = ChannelIdentity(channel="telegram", channel_user_id="111")
    channel = channel_with(403, {"ok": False, "description": "Forbidden: bot was blocked by the user"}, [])
    with pytest.raises(TelegramError) as info:
        channel.send(identity, OutgoingMessage("hi"))
    assert "blocked" in str(info.value)
    assert "TOKEN" not in str(info.value)


def test_channel_always_allowed() -> None:
    assert TelegramChannel("t").can_message_now(ChannelIdentity(), None) is True
