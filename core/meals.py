"""MealService: photo → review → saved Meal. Also meal-type detection and relabelling."""

import logging
import re
from dataclasses import asdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .formatting import format_review, meal_label
from .messages import IncomingMessage, OutgoingMessage
from .models import Meal, User
from .ports import FoodReviewer, ReviewerBusy, ReviewerError

logger = logging.getLogger(__name__)

MealType = Meal.MealType
RELABEL_WINDOW = timedelta(minutes=60)

BUSY_TEXT = "I'm a bit busy right now 😅 Please send that photo again in a minute."
ERROR_TEXT = "Sorry, I couldn't review that photo. Please try again, maybe with a clearer shot."
NOT_FOOD_TEXT = "Hmm, that doesn't look like food to me 🤔 Send a photo of your meal and I'll review it."

_CAPTION_WORDS: dict[str, str] = {
    "breakfast": MealType.BREAKFAST,
    "lunch": MealType.LUNCH,
    "snack": MealType.SNACK,
    "snacks": MealType.SNACK,
    "dinner": MealType.DINNER,
}
_WORD = re.compile(r"[a-z]+")


def local_now(user: User, now: datetime) -> datetime:
    return now.astimezone(ZoneInfo(user.timezone))


def meal_type_from_text(text: str | None) -> str | None:
    """The first meal-type keyword in `text`, if any."""
    for word in _WORD.findall((text or "").lower()):
        if word in _CAPTION_WORDS:
            return _CAPTION_WORDS[word]
    return None


def meal_type_for_time(local: datetime) -> str:
    t = local.time()
    if time(4) <= t < time(11):
        return MealType.BREAKFAST
    if time(11) <= t < time(16):
        return MealType.LUNCH
    if time(16) <= t < time(19):
        return MealType.SNACK
    return MealType.DINNER


def detect_meal_type(caption: str | None, local: datetime) -> str:
    return meal_type_from_text(caption) or meal_type_for_time(local)


def todays_meals(user: User, now: datetime) -> list[Meal]:
    """Meals eaten on the user's current local day, oldest first."""
    local = local_now(user, now)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return list(
        Meal.objects.filter(user=user, eaten_at__gte=start, eaten_at__lt=start + timedelta(days=1))
        .order_by("eaten_at")
    )


class MealService:
    def __init__(self, reviewer: FoodReviewer) -> None:
        self.reviewer = reviewer

    def handle(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage]:
        assert msg.image_bytes
        local = local_now(user, msg.received_at)
        meal_type = detect_meal_type(msg.text, local)
        earlier = todays_meals(user, msg.received_at)
        note = f"Logged as {meal_type}, local time {local:%H:%M}."
        if msg.text:
            note += f" User's caption: {msg.text.strip()}"

        try:
            review = self.reviewer.review(msg.image_bytes, user, earlier, note)
        except ReviewerBusy:
            logger.warning("reviewer busy for user %s", user.pk)
            return [OutgoingMessage(BUSY_TEXT)]
        except ReviewerError:
            logger.exception("review failed for user %s", user.pk)
            return [OutgoingMessage(ERROR_TEXT)]

        if not review.is_food:
            return [OutgoingMessage(NOT_FOOD_TEXT)]

        Meal.objects.create(
            user=user,
            meal_type=meal_type,
            eaten_at=msg.received_at,
            caption=(msg.text or "").strip(),
            dish_name=review.dish_name[:200],
            score=review.score,
            est_calories=review.est_calories,
            est_protein_g=review.est_protein_g,
            review_json=asdict(review),
        )
        logger.info("meal logged for user %s: %s", user.pk, meal_type)
        return [OutgoingMessage(format_review(review, meal_type))]

    def relabel(self, user: User, msg: IncomingMessage) -> list[OutgoingMessage] | None:
        """If `msg` is just a meal type sent soon after a meal, relabel that meal. Else None."""
        text = (msg.text or "").strip().lower().lstrip("/").rstrip(".!")
        new_type = _CAPTION_WORDS.get(text)
        if new_type is None:
            return None
        last = Meal.objects.filter(user=user).order_by("-eaten_at").first()
        if last is None or msg.received_at - last.eaten_at > RELABEL_WINDOW:
            return None
        last.meal_type = new_type
        last.save(update_fields=["meal_type"])
        name = last.dish_name or "your last meal"
        return [OutgoingMessage(f"Done — {name} is now logged as *{meal_label(new_type)}*.")]
