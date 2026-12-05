from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from core.commands import DELETE_KEPT_TEXT, DELETED_TEXT, EDIT_CANCELLED_TEXT, HELP_TEXT
from core.models import ChannelIdentity, Meal, ProcessedMessage, ReminderLog, User

from .conftest import NOW, Say

pytestmark = pytest.mark.django_db


def user() -> User:
    return User.objects.get()


def add_meal(meal_type: str, eaten_at: datetime, dish: str, cal: int | None = 400, pro: int | None = 10) -> None:
    Meal.objects.create(user=user(), meal_type=meal_type, eaten_at=eaten_at, dish_name=dish,
                        score=6, est_calories=cal, est_protein_g=pro)


# --- help / unknown ------------------------------------------------------------

@pytest.mark.parametrize("text", ["help", "HELP", "/help", "/start", "what is this", "help!"])
def test_help_and_unknown(onboarded: Say, text: str) -> None:
    replies = onboarded(text)
    assert replies[0].text == HELP_TEXT
    assert "Not medical advice" in HELP_TEXT


# --- today -------------------------------------------------------------------

def test_today_empty(onboarded: Say) -> None:
    assert "Nothing logged yet today" in onboarded("today")[0].text


def test_today_lists_meals_and_totals_in_local_day(onboarded: Say) -> None:
    add_meal("dinner", datetime(2026, 12, 4, 17, 0, tzinfo=UTC), "Yesterday's khichdi")  # 22:30 IST Dec 4
    add_meal("breakfast", datetime(2026, 12, 5, 2, 30, tzinfo=UTC), "Poha", 300, 6)  # 08:00 IST
    add_meal("lunch", datetime(2026, 12, 5, 7, 0, tzinfo=UTC), "Rajma chawal", 650, 18)  # 12:30 IST
    text = onboarded("/Today")[0].text
    assert text.startswith("*Today* · Sat 05 Dec")
    assert "khichdi" not in text
    assert text.index("Poha") < text.index("Rajma")
    assert "• *Breakfast* — Poha · 6/10 · approx. 300 kcal · 6 g protein" in text
    assert "*Total* approx. 950 kcal · 24 g protein" in text


# --- profile -----------------------------------------------------------------

def test_profile_shows_human_labels(onboarded: Say) -> None:
    text = onboarded("profile")[0].text
    for expected in ("Name: Asha", "Goal: Build muscle", "Diet: Veg", "Avoids: peanuts",
                     "26 y · 175 cm · 72 kg", "Activity: Moderate", "Health conditions: —", "Reminders: on"):
        assert expected in text


# --- edit --------------------------------------------------------------------

def test_edit_button_field(onboarded: Say) -> None:
    replies = onboarded("edit diet")
    assert "What's your diet?" in replies[0].text
    assert "veg" in [b.value for b in replies[0].buttons]
    replies = onboarded(button="vegan")
    assert replies[0].text == "Updated ✅"
    assert "Diet: Vegan" in replies[1].text
    assert user().diet == "vegan"
    assert user().onboarding_step == ""


def test_edit_alias_and_parsed_field(onboarded: Say) -> None:
    onboarded("Edit Weight")
    assert user().onboarding_step == "edit:body"
    onboarded("27, 176cm, 70kg")
    assert (user().age, user().height_cm, user().weight_kg) == (27, 176, Decimal("70.0"))


def test_edit_invalid_answer_reasks(onboarded: Say) -> None:
    onboarded("edit goal")
    replies = onboarded("be rich")
    assert "Please pick one of" in replies[0].text
    assert user().onboarding_step == "edit:goal"
    onboarded("lose weight")
    assert user().goal == "lose_weight"


def test_edit_skip_clears_skippable(onboarded: Say) -> None:
    onboarded("edit avoid")
    onboarded(button="skip")
    assert user().avoid == ""


def test_edit_cancel(onboarded: Say) -> None:
    onboarded("edit name")
    assert onboarded("cancel")[0].text == EDIT_CANCELLED_TEXT
    assert user().name == "Asha"
    assert user().onboarding_step == ""


def test_edit_unknown_or_missing_field_offers_choices(onboarded: Say) -> None:
    for text in ("edit", "edit shoe size", "edit consent"):
        replies = onboarded(text)
        assert "What would you like to change?" in replies[0].text
        assert "edit goal" in [b.value for b in replies[0].buttons]
    assert user().onboarding_step == ""
    onboarded(button="edit name")  # pressing a choice button starts that edit
    assert user().onboarding_step == "edit:name"


def test_meal_word_while_editing_is_an_answer_not_a_relabel(onboarded: Say) -> None:
    onboarded(image_bytes=b"jpeg")
    onboarded("edit name")
    onboarded("Dinner", received_at=NOW + timedelta(minutes=1))
    assert user().name == "Dinner"
    assert Meal.objects.get().meal_type == "lunch"


# --- reminders ---------------------------------------------------------------

def test_reminders_off_and_on(onboarded: Say) -> None:
    assert "*off*" in onboarded("Reminders OFF")[0].text
    assert user().reminders_on is False
    assert "*on*" in onboarded("/reminders on")[0].text
    assert user().reminders_on is True


def test_reminders_status(onboarded: Say) -> None:
    replies = onboarded("reminders")
    assert "Reminders are *on*" in replies[0].text
    assert [b.value for b in replies[0].buttons] == ["reminders on", "reminders off"]
    onboarded(button="reminders off")
    assert user().reminders_on is False


# --- delete my data ----------------------------------------------------------

def test_delete_requires_confirmation(onboarded: Say) -> None:
    replies = onboarded("Delete my data")
    assert "Are you sure?" in replies[0].text
    assert onboarded(button="delete_no")[0].text == DELETE_KEPT_TEXT
    assert User.objects.exists()
    assert user().onboarding_step == ""


def test_delete_anything_else_cancels(onboarded: Say) -> None:
    onboarded("delete my data")
    assert onboarded("hmm wait")[0].text == DELETE_KEPT_TEXT
    assert User.objects.exists()


def test_delete_removes_everything(onboarded: Say) -> None:
    onboarded(image_bytes=b"jpeg")
    ReminderLog.objects.create(user=user(), kind="lunch", date=NOW.date())
    onboarded("delete my data")
    assert onboarded(button="delete_yes")[0].text == DELETED_TEXT
    assert not User.objects.exists()
    assert not ChannelIdentity.objects.exists()
    assert not Meal.objects.exists()
    assert not ReminderLog.objects.exists()
    assert ProcessedMessage.objects.exists()  # dedup ids only, no personal data


def test_after_delete_next_message_starts_fresh(onboarded: Say) -> None:
    onboarded("delete my data")
    onboarded("yes")
    replies = onboarded("hi again")
    assert "I'm *MealMate*" in replies[0].text
    assert user().state == User.State.ONBOARDING


def test_profile_keeps_decimal_weight(onboarded: Say) -> None:
    User.objects.update(weight_kg=Decimal("80.5"))
    assert "175 cm · 80.5 kg" in onboarded("profile")[0].text
