"""Interfaces the core uses to reach the outside world. Adapters implement these."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Protocol

from .messages import OutgoingMessage

if TYPE_CHECKING:
    from .models import ChannelIdentity, Meal, User


class Channel(Protocol):
    def send(self, identity: "ChannelIdentity", message: OutgoingMessage) -> None: ...

    def can_message_now(self, identity: "ChannelIdentity", last_message_at: datetime | None) -> bool:
        """False when the platform forbids an unsolicited message (e.g. WhatsApp's 24h window)."""
        ...


@dataclass
class Suggestion:
    item: str
    why: str


@dataclass
class Review:
    is_food: bool
    dish_name: str
    cuisine: str
    score: int  # 1-10
    summary: str
    whats_good: list[str] = field(default_factory=list)
    add: list[Suggestion] = field(default_factory=list)
    est_calories: int | None = None
    est_protein_g: int | None = None
    nutrition_note: str = ""
    plating_tip: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"


class ReviewerError(Exception):
    """The reviewer failed (bad response, network error, ...)."""


class ReviewerBusy(ReviewerError):
    """Rate-limited; the user should try again in a minute."""


class FoodReviewer(Protocol):
    def review(
        self,
        image_bytes: bytes,
        profile: "User",
        todays_meals: list["Meal"],
        note: str | None,
    ) -> Review:
        """Raises ReviewerBusy on rate limit, ReviewerError otherwise."""
        ...
