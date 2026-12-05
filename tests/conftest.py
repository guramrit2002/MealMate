import itertools
from datetime import UTC, datetime
from typing import Any, Callable

import pytest

from core.container import build_engine
from core.engine import ConversationEngine
from core.messages import IncomingMessage, OutgoingMessage

from .fakes import FakeReviewer

NOW = datetime(2026, 12, 5, 7, 30, tzinfo=UTC)  # 13:00 IST
_ids = itertools.count(1)


def make_msg(text: str | None = None, *, user: str = "u1", channel: str = "sim", **kw: Any) -> IncomingMessage:
    kw.setdefault("message_id", f"m{next(_ids)}")
    kw.setdefault("received_at", NOW)
    return IncomingMessage(channel=channel, channel_user_id=user, text=text, **kw)


@pytest.fixture(autouse=True)
def _no_real_llm(settings: Any) -> None:
    settings.LLM_API_KEY = ""  # tests must never reach the network


@pytest.fixture
def reviewer() -> FakeReviewer:
    return FakeReviewer()


@pytest.fixture
def engine(reviewer: FakeReviewer) -> ConversationEngine:
    return build_engine(reviewer)


Say = Callable[..., list[OutgoingMessage]]


@pytest.fixture
def say(engine: ConversationEngine) -> Say:
    """say("text") or say(button="veg") → engine replies."""

    def _say(text: str | None = None, *, button: str | None = None, **kw: Any) -> list[OutgoingMessage]:
        return engine.handle(make_msg(text, button_value=button, **kw))

    return _say


ONBOARDING_ANSWERS: list[dict[str, str]] = [
    {"text": "Asha"},
    {"button": "build_muscle"},
    {"button": "veg"},
    {"text": "peanuts"},
    {"text": "26, 175cm, 72kg"},
    {"button": "moderate"},
    {"button": "skip"},
    {"button": "yes"},
]


@pytest.fixture
def onboarded(say: Say) -> Say:
    say("hi")
    for answer in ONBOARDING_ANSWERS:
        say(**answer)
    return say
