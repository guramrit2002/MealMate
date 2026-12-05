"""Cron entry point (every 15 min): lunch/dinner nudges and the nightly summary."""

from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction
from django.utils import timezone

from adapters.simulator import SimulatorChannel
from core.container import build_channels
from core.models import ChannelIdentity
from core.ports import Channel
from core.reminders import ReminderService


class _Rollback(Exception):
    pass


class Command(BaseCommand):
    help = "Send due reminders. Safe to run often: each reminder goes out at most once per day."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dry-run", action="store_true",
            help="print what would be sent (for every channel) and change nothing",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        now = timezone.now()
        if not options["dry_run"]:
            outcome = ReminderService(build_channels()).run(now)
            self.stdout.write(f"sent={outcome.sent} skipped_window={outcome.skipped_window} failed={outcome.failed}")
            return

        printer = SimulatorChannel(write=self._print)
        names = ChannelIdentity.objects.values_list("channel", flat=True).distinct()
        channels: dict[str, Channel] = {name: printer for name in names}
        try:
            with transaction.atomic():
                outcome = ReminderService(channels).run(now)
                raise _Rollback
        except _Rollback:
            pass
        self.stdout.write(f"(dry run) would send {outcome.sent}")

    def _print(self, text: str) -> None:
        self.stdout.write("---\n" + text)
