"""Run real photos through the configured reviewer, for prompt tuning. Nothing is saved."""

import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from core.container import build_reviewer
from core.formatting import format_review
from core.meals import detect_meal_type, local_now, todays_meals
from core.models import ChannelIdentity, User
from core.ports import ReviewerError


def sample_profile() -> User:
    """An unsaved profile used when --user isn't given."""
    return User(
        name="Test", goal="build_muscle", diet="veg", avoid="", conditions="", activity="moderate",
        age=28, height_cm=172, weight_kg=Decimal("70"),
    )


class Command(BaseCommand):
    help = "Review photos with the real LLM and print the result (prompt tuning)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("photos", nargs="+", type=Path)
        parser.add_argument("--user", help="channel_user_id of an existing user whose profile to use")
        parser.add_argument("--caption", help="caption to send with each photo")
        parser.add_argument("--raw", action="store_true", help="also print the raw model output")

    def handle(self, *args: Any, **options: Any) -> None:
        reviewer = build_reviewer()
        if reviewer is None:
            raise CommandError("LLM_API_KEY is not set in .env")
        profile = self._profile(options["user"])
        now = timezone.now()
        earlier = todays_meals(profile, now) if profile.pk else []
        meal_type = detect_meal_type(options["caption"], local_now(profile, now))

        for i, path in enumerate(options["photos"]):
            if i:
                time.sleep(2)  # stay well under the free-tier per-minute limits
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n=== {path} ==="))
            try:
                image = path.read_bytes()
            except OSError as err:
                self.stderr.write(f"cannot read: {err}")
                continue
            note = f"Logged as {meal_type}."
            if options["caption"]:
                note += f" User's caption: {options['caption']}"
            started = time.monotonic()
            try:
                review = reviewer.review(image, profile, earlier, note)
            except ReviewerError as err:
                self.stderr.write(f"{type(err).__name__}: {err}")
                self._print_raw(reviewer, options["raw"])
                continue
            self.stdout.write(f"({time.monotonic() - started:.1f}s, confidence {review.confidence})\n")
            self.stdout.write(format_review(review, meal_type) if review.is_food else "(not food)")
            self._print_raw(reviewer, options["raw"])

    def _profile(self, channel_user_id: str | None) -> User:
        if not channel_user_id:
            return sample_profile()
        identity = ChannelIdentity.objects.select_related("user").filter(channel_user_id=channel_user_id).first()
        if identity is None:
            raise CommandError(f"no user with channel_user_id {channel_user_id!r}")
        return identity.user

    def _print_raw(self, reviewer: Any, enabled: bool) -> None:
        if enabled and getattr(reviewer, "last_raw", None):
            self.stdout.write(self.style.HTTP_INFO("\n--- raw ---\n" + reviewer.last_raw))
