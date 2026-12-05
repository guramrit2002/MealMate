from pathlib import Path

import pytest

from adapters.simulator import SimulatorSession, render
from core.engine import ConversationEngine
from core.messages import Button, OutgoingMessage
from core.models import User

pytestmark = pytest.mark.django_db


def test_number_presses_shown_button(engine: ConversationEngine) -> None:
    session = SimulatorSession(engine.handle)
    session.send_line("hi")
    session.send_line("Asha")
    session.send_line("2")  # Build muscle
    assert User.objects.get().goal == "build_muscle"


def test_photo_command_sends_image(tmp_path: Path) -> None:
    sent = []
    photo = tmp_path / "meal.jpg"
    photo.write_bytes(b"jpeg")
    session = SimulatorSession(lambda m: sent.append(m) or [])
    session.send_line(f"/photo {photo} lunch")
    assert sent[0].image_bytes == b"jpeg"
    assert sent[0].text == "lunch"


def test_render_lists_buttons() -> None:
    out = render(OutgoingMessage("*Pick*", [Button("A", "a"), Button("B", "b")]))
    assert out == "*Pick*\n[1] A  [2] B"
