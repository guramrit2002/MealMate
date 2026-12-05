"""Chat with the bot in the terminal. `/photo path.jpg [caption]` sends an image, `/quit` exits."""

import sys
from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from adapters.simulator import SimulatorSession, render
from core.container import build_engine


class Command(BaseCommand):
    help = "Chat with the bot in the terminal."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--user", default="sim-user", help="simulated channel user id")

    def handle(self, *args: Any, **options: Any) -> None:
        engine = build_engine()
        session = SimulatorSession(engine.handle, user_id=options["user"])
        color = sys.stdout.isatty()
        self.stdout.write(
            f"Simulating user {options['user']!r}. Type a message; a number presses a button; "
            "/photo path.jpg [caption]; /quit to exit.\n"
        )
        while True:
            try:
                line = input("you> ")
            except (EOFError, KeyboardInterrupt):
                self.stdout.write("")
                return
            if line.strip() in {"/quit", "/exit"}:
                return
            if not line.strip():
                continue
            try:
                replies = session.send_line(line)
            except FileNotFoundError as err:
                self.stderr.write(f"(no such file: {err.filename})")
                continue
            for reply in replies:
                self.stdout.write("bot> " + render(reply, color).replace("\n", "\n     ") + "\n")
