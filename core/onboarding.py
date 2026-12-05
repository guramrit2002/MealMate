"""Onboarding: the questions are data; OnboardingFlow walks through them.

`ask()` and `parse_answer()` are reused by `edit <field>` later.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable

from .messages import Button, IncomingMessage, OutgoingMessage
from .models import User

SKIP = Button("Skip", "skip")
NONE_WORDS = {"no", "none", "nothing", "nil", "na", "n/a", "nope", "-"}


class InvalidAnswer(ValueError):
    """Raised by parsers; the message is shown to the user before re-asking."""


Parser = Callable[[str], dict[str, Any]]


@dataclass(frozen=True)
class Question:
    key: str
    prompt: str
    parse: Parser | None = None  # for free-text questions; button questions match options
    options: tuple[Button, ...] = ()
    skippable: bool = False
    skip_values: tuple[tuple[str, Any], ...] = ()  # field values stored on skip

    def buttons(self) -> list[Button]:
        return [*self.options, SKIP] if self.skippable else list(self.options)


# --- parsers -----------------------------------------------------------------

def parse_name(raw: str) -> dict[str, Any]:
    name = " ".join(raw.split())
    if not name or len(name) > 50:
        raise InvalidAnswer("Please send a name of up to 50 characters.")
    return {"name": name}


def free_text(field_name: str, max_len: int = 300) -> Parser:
    def parse(raw: str) -> dict[str, Any]:
        text = raw.strip()
        if text.lower().rstrip(".!") in NONE_WORDS:
            return {field_name: ""}
        if len(text) > max_len:
            raise InvalidAnswer(f"That's a bit long — please keep it under {max_len} characters.")
        return {field_name: text}

    return parse


_NUM_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(cm|kgs?|lbs?|m|years?|yrs?|y|yo)?\b", re.IGNORECASE)
BODY_HELP = "Please send age, height and weight like `26, 175cm, 72kg` (or tap Skip)."


def parse_body(raw: str) -> dict[str, Any]:
    """Parse e.g. '26, 175cm, 72kg', '26 1.75m 72 kg', '26 175 160lbs'."""
    age = height = weight = None
    plain: list[float] = []
    for number, unit in _NUM_UNIT.findall(raw):
        value = float(number)
        unit = unit.lower()
        if unit.startswith("y"):
            age = value
        elif unit == "cm":
            height = value
        elif unit == "m":
            height = value * 100
        elif unit.startswith("kg"):
            weight = value
        elif unit.startswith("lb"):
            weight = value * 0.45359237
        else:
            plain.append(value)
    # Unlabelled numbers fill the remaining slots in order: age, height, weight.
    for slot in ("age", "height", "weight"):
        if not plain:
            break
        if slot == "age" and age is None:
            age = plain.pop(0)
        elif slot == "height" and height is None:
            height = plain.pop(0)
        elif slot == "weight" and weight is None:
            weight = plain.pop(0)
    if plain or None in (age, height, weight):
        raise InvalidAnswer(BODY_HELP)
    assert age is not None and height is not None and weight is not None
    if not age.is_integer() or not 10 <= age <= 100:
        raise InvalidAnswer("Age should be a whole number between 10 and 100. " + BODY_HELP)
    if not 100 <= height <= 250:
        raise InvalidAnswer("Height should be between 100 and 250 cm. " + BODY_HELP)
    if not 25 <= weight <= 300:
        raise InvalidAnswer("Weight should be between 25 and 300 kg. " + BODY_HELP)
    return {
        "age": int(age),
        "height_cm": round(height),
        "weight_kg": Decimal(str(round(weight, 1))),
    }


# --- the questions -----------------------------------------------------------

QUESTIONS: tuple[Question, ...] = (
    Question("name", "What should I call you?", parse=parse_name),
    Question(
        "goal",
        "What's your main goal?",
        options=(
            Button("Lose weight", "lose_weight"),
            Button("Build muscle", "build_muscle"),
            Button("Eat healthier", "eat_healthier"),
        ),
    ),
    Question(
        "diet",
        "What's your diet?",
        options=(
            Button("Veg", "veg"),
            Button("Eggetarian", "eggetarian"),
            Button("Non-veg", "non_veg"),
            Button("Vegan", "vegan"),
            Button("Jain", "jain"),
        ),
    ),
    Question(
        "avoid",
        "Anything you avoid or are allergic to? (e.g. _peanuts, mushrooms_)",
        parse=free_text("avoid"),
        skippable=True,
        skip_values=(("avoid", ""),),
    ),
    Question(
        "body",
        "Your age, height and weight? (e.g. `26, 175cm, 72kg`)\nThis helps me estimate portions.",
        parse=parse_body,
        skippable=True,
        skip_values=(("age", None), ("height_cm", None), ("weight_kg", None)),
    ),
    Question(
        "activity",
        "How active are you?",
        options=(Button("Low", "low"), Button("Moderate", "moderate"), Button("High", "high")),
    ),
    Question(
        "conditions",
        "Any health condition I should keep in mind? (e.g. _diabetes, PCOS_)",
        parse=free_text("conditions"),
        skippable=True,
        skip_values=(("conditions", ""),),
    ),
    Question(
        "consent",
        "Last one: can I store your answers and meal reviews so I can personalise tips? "
        "I don't keep your photos.",
        options=(Button("Yes", "yes"), Button("No", "no")),
    ),
)
QUESTION_BY_KEY: dict[str, Question] = {q.key: q for q in QUESTIONS}

WELCOME = (
    "Hi! I'm *MealMate* 🍽️ Send me photos of your meals and I'll tell you what's good, "
    "what to add, and roughly how much protein and calories it has.\n\n"
    "_I'm not a doctor — my tips are general guidance, not medical advice._\n\n"
    "A few quick questions first."
)
CONSENT_DECLINED = (
    "No problem — but I can't work without storing your answers and meal reviews. "
    "If you change your mind, tap *Yes*."
)


def ask(question: Question, prefix: str = "") -> OutgoingMessage:
    text = f"{prefix}\n\n{question.prompt}" if prefix else question.prompt
    return OutgoingMessage(text, buttons=question.buttons())


def parse_answer(question: Question, msg: IncomingMessage) -> dict[str, Any]:
    """Turn a reply into field values for `question`. Raises InvalidAnswer."""
    raw = (msg.button_value or msg.text or "").strip()
    if not raw:
        raise InvalidAnswer("I need a text reply for this one.")
    if question.skippable and raw.lower().lstrip("/") == SKIP.value:
        return dict(question.skip_values)
    if question.options:
        wanted = raw.lower()
        for option in question.options:
            if wanted in (option.value, option.label.lower()):
                return {question.key: option.value}
        labels = " / ".join(o.label for o in question.options)
        raise InvalidAnswer(f"Please pick one of: {labels}.")
    assert question.parse is not None, f"question {question.key!r} has no parser"
    return question.parse(raw)


def apply_values(user: User, values: dict[str, Any]) -> None:
    for name, value in values.items():
        setattr(user, name, value)


class OnboardingFlow:
    def start(self, user: User) -> list[OutgoingMessage]:
        user.state = User.State.ONBOARDING
        user.onboarding_step = QUESTIONS[0].key
        user.save(update_fields=["state", "onboarding_step"])
        return [OutgoingMessage(WELCOME), ask(QUESTIONS[0])]

    def handle(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        question = QUESTION_BY_KEY.get(user.onboarding_step)
        if user.state == User.State.NEW or question is None:
            return self.start(user)

        try:
            values = parse_answer(question, msg)
        except InvalidAnswer as err:
            return [ask(question, prefix=str(err))]

        if question.key == "consent":
            return self._finish(user, values["consent"] == "yes", msg.received_at)

        apply_values(user, values)
        next_question = QUESTIONS[QUESTIONS.index(question) + 1]
        user.onboarding_step = next_question.key
        user.save()
        return [ask(next_question)]

    def _finish(self, user: User, consented: bool, now: datetime) -> list[OutgoingMessage]:
        if not consented:
            return [OutgoingMessage(CONSENT_DECLINED, buttons=QUESTION_BY_KEY["consent"].buttons())]
        user.consented_at = now
        user.state = User.State.ACTIVE
        user.onboarding_step = ""
        user.save()
        return [
            OutgoingMessage(
                f"All set, {user.name}! 🎉 Send me a photo of your next meal "
                "(add a caption like _lunch_ if you want).\nType *help* any time."
            )
        ]
