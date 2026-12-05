"""ReminderService: lunch/dinner nudges and the nightly summary. Run by cron every 15 minutes."""

import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.db import IntegrityError, transaction

from .formatting import format_day
from .meals import local_now, todays_meals
from .messages import OutgoingMessage
from .models import ChannelIdentity, Meal, ReminderLog, User
from .ports import Channel

logger = logging.getLogger(__name__)

Kind = ReminderLog.Kind
WINDOW = timedelta(minutes=60)  # still send if a cron run or two was missed


@dataclass(frozen=True)
class Schedule:
    kind: str
    at: time  # user's local time


SCHEDULE: tuple[Schedule, ...] = (
    Schedule(Kind.LUNCH, time(14, 0)),
    Schedule(Kind.DINNER, time(21, 0)),
    Schedule(Kind.SUMMARY, time(22, 0)),
)


def is_due(schedule: Schedule, local: datetime) -> bool:
    start = local.replace(hour=schedule.at.hour, minute=schedule.at.minute, second=0, microsecond=0)
    return start <= local < start + WINDOW


@dataclass
class Outcome:
    sent: int = 0
    skipped_window: int = 0  # channel refused (e.g. WhatsApp 24h rule)
    failed: int = 0


class ReminderService:
    def __init__(self, channels: dict[str, Channel]) -> None:
        self.channels = channels  # channel name → adapter; identities on other channels are skipped

    def run(self, now: datetime) -> Outcome:
        outcome = Outcome()
        users = User.objects.filter(state=User.State.ACTIVE, reminders_on=True)
        for user in users:
            local = local_now(user, now)
            for schedule in SCHEDULE:
                if not is_due(schedule, local):
                    continue
                if ReminderLog.objects.filter(user=user, kind=schedule.kind, date=local.date()).exists():
                    continue
                message = self.build_message(user, schedule.kind, now)
                if message is not None:
                    self._deliver(user, schedule.kind, local, message, outcome)
        return outcome

    def build_message(self, user: User, kind: str, now: datetime) -> OutgoingMessage | None:
        """The reminder to send, or None if it isn't needed today."""
        meals = todays_meals(user, now)
        name = f", {user.name}" if user.name else ""
        if kind == Kind.LUNCH:
            if any(m.meal_type == Meal.MealType.LUNCH for m in meals):
                return None
            return OutgoingMessage(f"Lunch time{name}? 🍛 Send me a photo of your lunch and I'll review it.")
        if kind == Kind.DINNER:
            if any(m.meal_type == Meal.MealType.DINNER for m in meals):
                return None
            return OutgoingMessage(f"Dinner time{name}? 🍽️ Snap your plate and I'll tell you what to add.")
        if kind == Kind.SUMMARY:
            if not meals:
                return None
            day = format_day("Your day", meals, local_now(user, now))
            return OutgoingMessage(
                f"{day}\n\nNice work logging today 🌙 Good night!\n_Turn these off with_ *reminders off*"
            )
        raise ValueError(f"unknown reminder kind {kind!r}")

    def _deliver(self, user: User, kind: str, local: datetime, message: OutgoingMessage, outcome: Outcome) -> None:
        identity = self._identity(user)
        if identity is None:
            return
        channel = self.channels[identity.channel]
        if not channel.can_message_now(identity, user.last_message_at):
            outcome.skipped_window += 1
            return
        # Claim the slot first so overlapping runs can never double-send.
        try:
            with transaction.atomic():
                log = ReminderLog.objects.create(user=user, kind=kind, date=local.date())
        except IntegrityError:
            return
        try:
            channel.send(identity, message)
        except Exception:
            logger.exception("sending %s reminder to user %s failed", kind, user.pk)
            log.delete()  # let the next run retry
            outcome.failed += 1
            return
        logger.info("sent %s reminder to user %s", kind, user.pk)
        outcome.sent += 1

    def _identity(self, user: User) -> ChannelIdentity | None:
        """The user's most recently linked identity on a configured channel."""
        return (
            user.identities.filter(channel__in=list(self.channels)).order_by("-id").first()
        )
