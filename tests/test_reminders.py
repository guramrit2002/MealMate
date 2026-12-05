from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command

from core.models import ChannelIdentity, Meal, ReminderLog, User
from core.reminders import ReminderService

from .fakes import FakeChannel

pytestmark = pytest.mark.django_db
IST = ZoneInfo("Asia/Kolkata")


def ist(hour: int, minute: int = 0, day: int = 5) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=IST)


def make_user(channel: str = "telegram", **kw: object) -> User:
    defaults: dict[str, object] = dict(name="Asha", state=User.State.ACTIVE, consented_at=ist(9))
    defaults.update(kw)
    user = User.objects.create(**defaults)
    ChannelIdentity.objects.create(user=user, channel=channel, channel_user_id=f"id{user.pk}")
    return user


def log_meal(user: User, meal_type: str, at: datetime) -> None:
    Meal.objects.create(user=user, meal_type=meal_type, eaten_at=at, dish_name="Poha",
                        score=6, est_calories=300, est_protein_g=6)


@pytest.fixture
def channel() -> FakeChannel:
    return FakeChannel()


@pytest.fixture
def service(channel: FakeChannel) -> ReminderService:
    return ReminderService({"telegram": channel})


def texts(channel: FakeChannel) -> list[str]:
    return [m.text for _, m in channel.sent]


# --- time windows ------------------------------------------------------------

@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [(13, 59, 0), (14, 0, 1), (14, 59, 1), (15, 0, 0), (20, 59, 0), (21, 0, 1), (21, 45, 1), (22, 0, 0)],
)
def test_nudge_windows(service: ReminderService, channel: FakeChannel, hour: int, minute: int, expected: int) -> None:
    make_user()
    service.run(ist(hour, minute))
    assert len(channel.sent) == expected


def test_lunch_nudge_text(service: ReminderService, channel: FakeChannel) -> None:
    make_user()
    service.run(ist(14, 5))
    assert texts(channel) == ["Lunch time, Asha? 🍛 Send me a photo of your lunch and I'll review it."]
    assert ReminderLog.objects.get().kind == "lunch"


def test_uses_user_timezone(service: ReminderService, channel: FakeChannel) -> None:
    make_user(timezone="Europe/London")
    service.run(ist(14, 5))  # 08:35 in London
    assert channel.sent == []
    service.run(datetime(2026, 12, 5, 14, 5, tzinfo=UTC))  # 14:05 London
    assert len(channel.sent) == 1


# --- conditions --------------------------------------------------------------

def test_no_lunch_nudge_if_lunch_logged(service: ReminderService, channel: FakeChannel) -> None:
    user = make_user()
    log_meal(user, "lunch", ist(13))
    service.run(ist(14, 5))
    assert channel.sent == []


def test_lunch_logged_yesterday_does_not_count(service: ReminderService, channel: FakeChannel) -> None:
    user = make_user()
    log_meal(user, "lunch", ist(13, day=4))
    service.run(ist(14, 5))
    assert len(channel.sent) == 1


def test_no_dinner_nudge_if_dinner_logged(service: ReminderService, channel: FakeChannel) -> None:
    user = make_user()
    log_meal(user, "dinner", ist(20))
    service.run(ist(21, 15))
    assert channel.sent == []


def test_summary_only_when_something_logged(service: ReminderService, channel: FakeChannel) -> None:
    user = make_user()
    service.run(ist(22, 5))
    assert channel.sent == []
    log_meal(user, "breakfast", ist(8))
    service.run(ist(22, 20))
    [text] = texts(channel)
    assert text.startswith("*Your day* · Sat 05 Dec")
    assert "Poha" in text and "approx. 300 kcal" in text
    assert "reminders off" in text


@pytest.mark.parametrize(
    "kw", [dict(reminders_on=False), dict(state=User.State.ONBOARDING), dict(state=User.State.NEW)]
)
def test_skips_inactive_or_opted_out(service: ReminderService, channel: FakeChannel, kw: dict[str, object]) -> None:
    make_user(**kw)
    service.run(ist(14, 5))
    assert channel.sent == []


# --- once per day ------------------------------------------------------------

def test_once_per_kind_per_day(service: ReminderService, channel: FakeChannel) -> None:
    make_user()
    for minute in (0, 15, 30, 45):
        service.run(ist(14, minute))
    assert len(channel.sent) == 1
    service.run(ist(14, 0, day=6))  # next day → again
    assert len(channel.sent) == 2


def test_existing_log_from_another_run_blocks_send(service: ReminderService, channel: FakeChannel) -> None:
    user = make_user()
    ReminderLog.objects.create(user=user, kind="lunch", date=ist(14).date())
    service.run(ist(14, 5))
    assert channel.sent == []


# --- channel rules -----------------------------------------------------------

def test_can_message_now_false_skips_and_retries_later(service: ReminderService, channel: FakeChannel) -> None:
    make_user()
    channel.allowed = False
    outcome = service.run(ist(14, 5))
    assert (outcome.sent, outcome.skipped_window) == (0, 1)
    assert not ReminderLog.objects.exists()
    channel.allowed = True
    service.run(ist(14, 20))
    assert len(channel.sent) == 1


def test_can_message_now_gets_last_message_at(service: ReminderService, channel: FakeChannel) -> None:
    seen: list[object] = []
    channel.can_message_now = lambda identity, last: seen.append(last) or True  # type: ignore[method-assign]
    make_user(last_message_at=ist(9, 30))
    service.run(ist(14, 5))
    assert seen == [ist(9, 30)]


def test_send_failure_releases_log_for_retry(service: ReminderService, channel: FakeChannel) -> None:
    make_user()

    def boom(*a: object) -> None:
        raise RuntimeError("network down")

    channel.send = boom  # type: ignore[method-assign]
    outcome = service.run(ist(14, 5))
    assert outcome.failed == 1
    assert not ReminderLog.objects.exists()


def test_user_on_unconfigured_channel_is_skipped(service: ReminderService, channel: FakeChannel) -> None:
    make_user(channel="whatsapp")
    service.run(ist(14, 5))
    assert channel.sent == []
    assert not ReminderLog.objects.exists()


def test_prefers_newest_identity_on_configured_channel(channel: FakeChannel) -> None:
    user = make_user(channel="telegram")
    ChannelIdentity.objects.create(user=user, channel="whatsapp", channel_user_id="wa")
    other = FakeChannel()
    ReminderService({"telegram": channel, "whatsapp": other}).run(ist(14, 5))
    assert channel.sent == [] and len(other.sent) == 1
    assert other.sent[0][0].channel_user_id == "wa"


# --- command -----------------------------------------------------------------

def test_dry_run_changes_nothing(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    make_user()
    monkeypatch.setattr("django.utils.timezone.now", lambda: ist(14, 5))
    call_command("send_reminders", "--dry-run")
    out = capsys.readouterr().out
    assert "Lunch time, Asha?" in out and "would send 1" in out
    assert not ReminderLog.objects.exists()


def test_command_without_channels_sends_nothing(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    make_user()
    monkeypatch.setattr("django.utils.timezone.now", lambda: ist(14, 5) + timedelta(seconds=1))
    call_command("send_reminders")
    assert "sent=0" in capsys.readouterr().out
