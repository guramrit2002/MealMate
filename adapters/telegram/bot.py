"""Telegram adapter (python-telegram-bot, polling). Converts updates ⇄ core messages."""

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from asgiref.sync import sync_to_async
from django.utils import timezone
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.constants import ChatAction, ChatType, ParseMode
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, ContextTypes, MessageHandler, filters

from core.messages import IncomingMessage, OutgoingMessage

from .rendering import keyboard_rows, to_html

logger = logging.getLogger(__name__)

CHANNEL = "telegram"
Handler = Callable[[IncomingMessage], list[OutgoingMessage]]
Download = Callable[[str], Awaitable[bytes]]

ERROR_TEXT = "Sorry, something went wrong on my side. Please try again in a moment."
UNSUPPORTED_TEXT = "I can only read text and photos for now 🙂"
BOT_COMMANDS = [
    BotCommand("today", "What you've logged today"),
    BotCommand("profile", "Your saved details"),
    BotCommand("reminders", "Turn reminders on or off"),
    BotCommand("help", "How to use MealMate"),
]

SUPPORTED = filters.TEXT | filters.PHOTO | filters.Document.IMAGE


def _base(update: Update, message_id: str, received_at: datetime) -> dict[str, object]:
    user = update.effective_user
    assert user is not None
    return dict(
        channel=CHANNEL,
        channel_user_id=str(user.id),
        message_id=message_id,
        received_at=received_at,
        display_name=user.first_name,
    )


async def to_incoming(update: Update, download: Download) -> IncomingMessage | None:
    """Convert a private-chat message or button press. Returns None for anything else."""
    chat = update.effective_chat
    if chat is None or chat.type != ChatType.PRIVATE or update.effective_user is None:
        return None

    if (query := update.callback_query) is not None:
        return IncomingMessage(**_base(update, f"cb:{query.id}", timezone.now()), button_value=query.data)  # type: ignore[arg-type]

    message = update.message
    if message is None:
        return None
    base = _base(update, f"{chat.id}:{message.message_id}", message.date)
    if message.photo:
        largest = max(message.photo, key=lambda p: p.width * p.height)
        return IncomingMessage(**base, image_bytes=await download(largest.file_id), text=message.caption)  # type: ignore[arg-type]
    if message.document and (message.document.mime_type or "").startswith("image/"):
        return IncomingMessage(**base, image_bytes=await download(message.document.file_id), text=message.caption)  # type: ignore[arg-type]
    if message.text:
        return IncomingMessage(**base, text=message.text)  # type: ignore[arg-type]
    return None


def reply_markup(reply: OutgoingMessage) -> InlineKeyboardMarkup | None:
    if not reply.buttons:
        return None
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(b.label, callback_data=b.value) for b in row] for row in keyboard_rows(reply.buttons)]
    )


class TelegramBot:
    def __init__(self, handler: Handler) -> None:
        # thread_sensitive: all ORM work runs on one thread, so SQLite never sees concurrent writers
        self.handle = sync_to_async(handler, thread_sensitive=True)

    def build_application(self, token: str) -> Application:
        app = Application.builder().token(token).post_init(self._post_init).build()
        app.add_handler(CallbackQueryHandler(self.on_update))
        app.add_handler(MessageHandler(filters.ChatType.PRIVATE & SUPPORTED, self.on_update))
        app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~SUPPORTED & ~filters.COMMAND, self.on_unsupported))
        app.add_error_handler(self.on_error)
        return app

    async def _post_init(self, app: Application) -> None:
        await app.bot.set_my_commands(BOT_COMMANDS)
        me = await app.bot.get_me()
        logger.info("Telegram bot @%s is running", me.username)

    async def on_update(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        async def download(file_id: str) -> bytes:
            file = await context.bot.get_file(file_id)
            return bytes(await file.download_as_bytearray())

        if (query := update.callback_query) is not None:
            await query.answer()
            if isinstance(query.message, Message):
                await _drop_keyboard(query.message)

        chat = update.effective_chat
        if update.message and (update.message.photo or update.message.document) and chat:
            await context.bot.send_chat_action(chat.id, ChatAction.TYPING)  # reviews take a few seconds

        incoming = await to_incoming(update, download)
        if incoming is None or chat is None:
            return
        replies = await self.handle(incoming)
        for reply in replies:
            await context.bot.send_message(
                chat.id, to_html(reply.text), parse_mode=ParseMode.HTML, reply_markup=reply_markup(reply)
            )

    async def on_unsupported(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.effective_chat:
            await context.bot.send_message(update.effective_chat.id, UNSUPPORTED_TEXT)

    async def on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        logger.error("error handling Telegram update", exc_info=context.error)
        if isinstance(update, Update) and update.effective_chat:
            try:
                await context.bot.send_message(update.effective_chat.id, ERROR_TEXT)
            except TelegramError:
                logger.exception("could not send error message")


async def _drop_keyboard(message: Message) -> None:
    """Remove buttons once one is pressed, so old choices can't be pressed again."""
    try:
        await message.edit_reply_markup(reply_markup=None)
    except TelegramError:
        pass  # message too old or already edited
