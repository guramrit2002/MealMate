from decimal import Decimal

import pytest

from core.models import User
from core.onboarding import QUESTIONS, WELCOME

from .conftest import NOW, ONBOARDING_ANSWERS, Say

pytestmark = pytest.mark.django_db


def user() -> User:
    return User.objects.get()


def test_first_message_starts_onboarding(say: Say) -> None:
    replies = say("hi")
    assert replies[0].text == WELCOME
    assert "not medical advice" in replies[0].text
    assert replies[1].text == QUESTIONS[0].prompt
    assert user().state == User.State.ONBOARDING
    assert user().name == ""  # the greeting isn't taken as a name


def test_happy_path(say: Say) -> None:
    say("hi")
    for answer in ONBOARDING_ANSWERS[:-1]:
        say(**answer)
    replies = say(button="yes")
    assert "All set, Asha" in replies[0].text
    u = user()
    assert u.state == User.State.ACTIVE
    assert (u.name, u.goal, u.diet, u.avoid, u.activity, u.conditions) == (
        "Asha", "build_muscle", "veg", "peanuts", "moderate", "",
    )
    assert (u.age, u.height_cm, u.weight_kg) == (26, 175, Decimal("72.0"))
    assert u.consented_at == NOW
    assert u.onboarding_step == ""


def test_button_answer_by_typed_label(say: Say) -> None:
    say("hi")
    say("Asha")
    say("lose WEIGHT")
    assert user().goal == "lose_weight"
    assert user().onboarding_step == "diet"


def test_invalid_button_answer_reasks(say: Say) -> None:
    say("hi")
    say("Asha")
    replies = say("get rich")
    assert len(replies) == 1
    assert "Please pick one of: Lose weight / Build muscle / Eat healthier" in replies[0].text
    assert replies[0].text.endswith(QUESTIONS[1].prompt)
    assert [b.value for b in replies[0].buttons] == ["lose_weight", "build_muscle", "eat_healthier"]
    assert user().onboarding_step == "goal"


def test_invalid_body_reasks(say: Say) -> None:
    say("hi")
    for answer in ONBOARDING_ANSWERS[:4]:
        say(**answer)
    replies = say("tall and strong")
    assert "26, 175cm, 72kg" in replies[0].text
    assert user().onboarding_step == "body"


def test_image_during_onboarding_reasks(say: Say) -> None:
    say("hi")
    replies = say(image_bytes=b"jpeg")
    assert replies[0].text.endswith(QUESTIONS[0].prompt)
    assert user().onboarding_step == "name"


def test_skip_skippable_questions(say: Say) -> None:
    say("hi")
    say("Asha")
    say(button="eat_healthier")
    say(button="vegan")
    say("skip")  # avoid, typed
    say("/skip")  # body
    assert user().onboarding_step == "activity"
    u = user()
    assert (u.avoid, u.age, u.height_cm, u.weight_kg) == ("", None, None, None)


def test_skip_not_allowed_on_required_question(say: Say) -> None:
    say("hi")
    say("Asha")
    replies = say("skip")
    assert "Please pick one of" in replies[0].text
    assert user().onboarding_step == "goal"


def test_none_word_clears_free_text(say: Say) -> None:
    say("hi")
    say("Asha")
    say(button="eat_healthier")
    say(button="veg")
    say("None")
    assert user().avoid == ""
    assert user().onboarding_step == "body"


def test_skippable_questions_offer_skip_button(say: Say) -> None:
    say("hi")
    say("Asha")
    say(button="eat_healthier")
    replies = say(button="veg")
    assert [b.value for b in replies[0].buttons] == ["skip"]


def test_consent_no_keeps_user_inactive(say: Say) -> None:
    say("hi")
    for answer in ONBOARDING_ANSWERS[:-1]:
        say(**answer)
    replies = say(button="no")
    assert "can't work without" in replies[0].text
    assert [b.value for b in replies[0].buttons] == ["yes", "no"]
    assert user().state == User.State.ONBOARDING
    assert user().consented_at is None
    say(button="yes")  # change of mind still works
    assert user().state == User.State.ACTIVE
