from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from core.messages import OutgoingMessage
from core.models import ChannelIdentity, Meal, User
from core.ports import Review, Suggestion


def sample_review(**overrides: Any) -> Review:
    data: dict[str, Any] = dict(
        is_food=True,
        dish_name="Rajma chawal",
        cuisine="North Indian",
        score=7,
        summary="Hearty and filling, a bit low on veggies.",
        whats_good=["Rajma gives plant protein", "Home-cooked"],
        add=[Suggestion("A bowl of curd", "adds protein and cools the meal")],
        est_calories=550,
        est_protein_g=18,
        nutrition_note="Carb-heavy; protein is moderate.",
        plating_tip="Fill half the plate with salad.",
        confidence="high",
    )
    data.update(overrides)
    return Review(**data)


@dataclass
class ReviewCall:
    image_bytes: bytes
    profile: User
    todays_meals: list[Meal]
    note: str | None


@dataclass
class FakeReviewer:
    result: Review | Exception = field(default_factory=sample_review)
    calls: list[ReviewCall] = field(default_factory=list)

    def review(self, image_bytes: bytes, profile: User, todays_meals: list[Meal], note: str | None) -> Review:
        self.calls.append(ReviewCall(image_bytes, profile, list(todays_meals), note))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@dataclass
class FakeChannel:
    sent: list[tuple[ChannelIdentity, OutgoingMessage]] = field(default_factory=list)
    allowed: bool = True

    def send(self, identity: ChannelIdentity, message: OutgoingMessage) -> None:
        self.sent.append((identity, message))

    def can_message_now(self, identity: ChannelIdentity, last_message_at: datetime | None) -> bool:
        return self.allowed
