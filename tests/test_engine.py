import pytest

from core.commands import HELP_TEXT
from core.engine import MEALS_NOT_READY, ConversationEngine
from core.models import ChannelIdentity, ProcessedMessage, User

from core.container import build_engine

from .conftest import NOW, ONBOARDING_ANSWERS, Say, make_msg

pytestmark = pytest.mark.django_db


def test_duplicate_message_ignored(engine: ConversationEngine) -> None:
    msg = make_msg("hi", message_id="same")
    assert engine.handle(msg)
    assert engine.handle(msg) == []
    assert User.objects.get().onboarding_step == "name"


def test_same_message_id_on_other_channel_not_a_duplicate(engine: ConversationEngine) -> None:
    engine.handle(make_msg("hi", message_id="x", channel="sim"))
    assert engine.handle(make_msg("hi", message_id="x", channel="telegram"))


def test_failure_releases_dedup_so_retry_works(engine: ConversationEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(engine.onboarding, "handle", boom)
    with pytest.raises(RuntimeError):
        engine.handle(make_msg("hi", message_id="retry-me"))
    assert not ProcessedMessage.objects.exists()


def test_creates_user_and_identity_once(say: Say) -> None:
    say("hi")
    say("Asha")
    assert User.objects.count() == 1
    identity = ChannelIdentity.objects.get()
    assert (identity.channel, identity.channel_user_id) == ("sim", "u1")


def test_different_users_are_separate(say: Say) -> None:
    say("hi", user="a")
    say("hi", user="b")
    assert User.objects.count() == 2


def test_updates_last_message_at(say: Say) -> None:
    say("hi")
    assert User.objects.get().last_message_at == NOW


def test_active_text_goes_to_commands(onboarded: Say) -> None:
    assert onboarded("whatever")[0].text == HELP_TEXT


def test_active_image_without_meal_service() -> None:
    engine = build_engine()  # no LLM key configured → no meal service
    engine.handle(make_msg("hi"))
    for answer in ONBOARDING_ANSWERS:
        engine.handle(make_msg(answer.get("text"), button_value=answer.get("button")))
    assert engine.handle(make_msg(image_bytes=b"jpeg"))[0].text == MEALS_NOT_READY


def test_naive_datetime_rejected() -> None:
    from datetime import datetime

    with pytest.raises(ValueError):
        make_msg("hi", received_at=datetime(2026, 1, 1))


def test_repr_hides_image_bytes() -> None:
    assert "secret" not in repr(make_msg(image_bytes=b"secret"))
