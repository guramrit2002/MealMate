from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from core.commands import HELP_TEXT
from core.meals import (
    BUSY_TEXT, ERROR_TEXT, NOT_FOOD_TEXT, detect_meal_type, meal_type_for_time, meal_type_from_text,
)
from core.models import Meal, User
from core.ports import ReviewerBusy, ReviewerError

from .conftest import NOW, Say
from .fakes import FakeReviewer, sample_review

IST = ZoneInfo("Asia/Kolkata")


def at_ist(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 5, hour, minute, tzinfo=IST)


# --- detection (pure) --------------------------------------------------------

@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (4, 0, "breakfast"), (10, 59, "breakfast"),
        (11, 0, "lunch"), (15, 59, "lunch"),
        (16, 0, "snack"), (18, 59, "snack"),
        (19, 0, "dinner"), (23, 30, "dinner"), (0, 0, "dinner"), (3, 59, "dinner"),
    ],
)
def test_meal_type_by_local_time(hour: int, minute: int, expected: str) -> None:
    assert meal_type_for_time(at_ist(hour, minute)) == expected


@pytest.mark.parametrize(
    ("caption", "expected"),
    [("Breakfast!", "breakfast"), ("late LUNCH today", "lunch"), ("evening snacks", "snack"),
     ("dinner", "dinner"), ("lunchbox", None), ("", None), (None, None)],
)
def test_meal_type_from_caption(caption: str | None, expected: str | None) -> None:
    assert meal_type_from_text(caption) == expected


def test_caption_overrides_time() -> None:
    assert detect_meal_type("dinner", at_ist(8)) == "dinner"
    assert detect_meal_type("yum", at_ist(8)) == "breakfast"


# --- MealService via the engine ---------------------------------------------



def meal() -> Meal:
    return Meal.objects.get()


@pytest.mark.django_db
def test_photo_is_reviewed_and_saved(onboarded: Say, reviewer: FakeReviewer) -> None:
    replies = onboarded(image_bytes=b"jpeg")  # NOW = 13:00 IST
    text = replies[0].text
    assert "*Rajma chawal* · 7/10" in text
    assert "approx. 550 kcal · 18 g protein" in text
    assert text.endswith('Logged as Lunch · reply "dinner" to change')
    m = meal()
    assert (m.meal_type, m.dish_name, m.score, m.est_calories, m.est_protein_g) == ("lunch", "Rajma chawal", 7, 550, 18)
    assert m.eaten_at == NOW
    assert m.image_path is None
    assert m.review_json["add"][0]["item"] == "A bowl of curd"
    assert reviewer.calls[0].image_bytes == b"jpeg"
    assert reviewer.calls[0].profile.name == "Asha"


@pytest.mark.django_db
def test_meal_type_uses_user_timezone(onboarded: Say) -> None:
    User.objects.update(timezone="Europe/London")
    onboarded(image_bytes=b"jpeg")  # 07:30 in London
    assert meal().meal_type == "breakfast"


@pytest.mark.django_db
def test_caption_sets_type_and_is_passed_as_note(onboarded: Say, reviewer: FakeReviewer) -> None:
    onboarded("my dinner from last night", image_bytes=b"jpeg")
    assert meal().meal_type == "dinner"
    assert meal().caption == "my dinner from last night"
    assert "my dinner from last night" in (reviewer.calls[0].note or "")


@pytest.mark.django_db
def test_todays_earlier_meals_passed_to_reviewer(onboarded: Say, reviewer: FakeReviewer) -> None:
    user = User.objects.get()
    # 23:00 IST yesterday — a different local day, must be excluded
    Meal.objects.create(user=user, meal_type="dinner", eaten_at=datetime(2026, 12, 4, 17, 30, tzinfo=UTC), dish_name="old")
    # 08:00 IST today
    Meal.objects.create(user=user, meal_type="breakfast", eaten_at=datetime(2026, 12, 5, 2, 30, tzinfo=UTC), dish_name="poha")
    onboarded(image_bytes=b"jpeg")
    assert [m.dish_name for m in reviewer.calls[0].todays_meals] == ["poha"]


@pytest.mark.django_db
@pytest.mark.parametrize(("error", "expected"), [(ReviewerBusy("429"), BUSY_TEXT), (ReviewerError("bad"), ERROR_TEXT)])
def test_reviewer_errors_give_friendly_reply(onboarded: Say, reviewer: FakeReviewer, error: Exception, expected: str) -> None:
    reviewer.result = error
    assert onboarded(image_bytes=b"jpeg")[0].text == expected
    assert not Meal.objects.exists()


@pytest.mark.django_db
def test_not_food_is_not_saved(onboarded: Say, reviewer: FakeReviewer) -> None:
    reviewer.result = sample_review(is_food=False)
    assert onboarded(image_bytes=b"jpeg")[0].text == NOT_FOOD_TEXT
    assert not Meal.objects.exists()


@pytest.mark.django_db
def test_relabel_right_after_meal(onboarded: Say) -> None:
    onboarded(image_bytes=b"jpeg")
    replies = onboarded("Dinner", received_at=NOW + timedelta(minutes=2))
    assert "now logged as *Dinner*" in replies[0].text
    assert meal().meal_type == "dinner"


@pytest.mark.django_db
def test_relabel_too_late_falls_through_to_commands(onboarded: Say) -> None:
    onboarded(image_bytes=b"jpeg")
    replies = onboarded("dinner", received_at=NOW + timedelta(hours=2))
    assert replies[0].text == HELP_TEXT
    assert meal().meal_type == "lunch"


@pytest.mark.django_db
def test_meal_word_without_any_meal_is_a_command(onboarded: Say) -> None:
    assert onboarded("snack")[0].text == HELP_TEXT
