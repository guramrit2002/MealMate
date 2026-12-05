import datetime as dt

import pytest
from django.db import IntegrityError

from core.models import ChannelIdentity, Meal, ProcessedMessage, ReminderLog, User

pytestmark = pytest.mark.django_db


def test_user_defaults() -> None:
    user = User.objects.create()
    assert user.state == User.State.NEW
    assert user.timezone == "Asia/Kolkata"
    assert user.reminders_on is True


def test_channel_identity_unique() -> None:
    user = User.objects.create()
    ChannelIdentity.objects.create(user=user, channel="telegram", channel_user_id="42")
    with pytest.raises(IntegrityError):
        ChannelIdentity.objects.create(user=user, channel="telegram", channel_user_id="42")


def test_same_id_on_different_channels_allowed() -> None:
    user = User.objects.create()
    ChannelIdentity.objects.create(user=user, channel="telegram", channel_user_id="42")
    ChannelIdentity.objects.create(user=user, channel="whatsapp", channel_user_id="42")
    assert user.identities.count() == 2


def test_processed_message_unique() -> None:
    ProcessedMessage.objects.create(channel="telegram", message_id="1")
    with pytest.raises(IntegrityError):
        ProcessedMessage.objects.create(channel="telegram", message_id="1")


def test_reminder_once_per_kind_per_day() -> None:
    user = User.objects.create()
    day = dt.date(2026, 12, 4)
    ReminderLog.objects.create(user=user, kind=ReminderLog.Kind.LUNCH, date=day)
    ReminderLog.objects.create(user=user, kind=ReminderLog.Kind.DINNER, date=day)
    with pytest.raises(IntegrityError):
        ReminderLog.objects.create(user=user, kind=ReminderLog.Kind.LUNCH, date=day)


def test_deleting_user_cascades() -> None:
    user = User.objects.create()
    ChannelIdentity.objects.create(user=user, channel="sim", channel_user_id="me")
    Meal.objects.create(user=user, meal_type=Meal.MealType.LUNCH, eaten_at=dt.datetime(2026, 12, 4, 8, tzinfo=dt.UTC))
    ReminderLog.objects.create(user=user, kind=ReminderLog.Kind.SUMMARY, date=dt.date(2026, 12, 4))
    user.delete()
    assert not ChannelIdentity.objects.exists()
    assert not Meal.objects.exists()
    assert not ReminderLog.objects.exists()
