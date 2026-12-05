"""Start the Telegram bot (long polling — no public URL needed). Ctrl+C to stop."""

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from adapters.telegram.bot import TelegramBot
from core.container import build_engine


class Command(BaseCommand):
    help = "Run the Telegram bot in polling mode."

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.TELEGRAM_BOT_TOKEN:
            raise CommandError("TELEGRAM_BOT_TOKEN is not set in .env (get one from @BotFather)")
        engine = build_engine()
        if engine.meals is None:
            self.stderr.write(self.style.WARNING("LLM_API_KEY is not set: photos will get a 'not switched on' reply"))
        app = TelegramBot(engine.handle).build_application(settings.TELEGRAM_BOT_TOKEN)
        self.stdout.write("Starting Telegram bot (polling). Ctrl+C to stop.")
        app.run_polling(allowed_updates=["message", "callback_query"])
