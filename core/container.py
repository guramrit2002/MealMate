"""Composition root: the one place that decides which adapter implements which port.

This module (and management commands) may import from `adapters/`; the rest of `core/` must not.
"""

from django.conf import settings

from .commands import CommandHandler
from .engine import ConversationEngine
from .meals import MealService
from .onboarding import OnboardingFlow
from .ports import Channel, FoodReviewer


def build_reviewer() -> FoodReviewer | None:
    """The configured reviewer, or None when no LLM key is set."""
    if not settings.LLM_API_KEY:
        return None
    from adapters.groq_reviewer import GroqReviewer

    return GroqReviewer.from_settings(
        base_url=settings.LLM_BASE_URL,
        api_key=settings.LLM_API_KEY,
        model=settings.LLM_MODEL,
        reasoning_effort=settings.LLM_REASONING_EFFORT,
    )


def build_engine(reviewer: FoodReviewer | None = None) -> ConversationEngine:
    reviewer = reviewer or build_reviewer()
    return ConversationEngine(
        onboarding=OnboardingFlow(),
        commands=CommandHandler(),
        meals=MealService(reviewer) if reviewer else None,
    )


def build_channels() -> dict[str, Channel]:
    """Adapters that can deliver unsolicited messages (reminders), keyed by channel name."""
    channels: dict[str, Channel] = {}
    if settings.TELEGRAM_BOT_TOKEN:
        from adapters.telegram.channel import TelegramChannel

        channels["telegram"] = TelegramChannel(settings.TELEGRAM_BOT_TOKEN)
    return channels
