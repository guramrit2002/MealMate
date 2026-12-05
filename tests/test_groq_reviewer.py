import base64
import io
from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import groq
import httpx
import pytest
from PIL import Image

from adapters.groq_reviewer import GroqReviewer, build_messages, describe_profile, extract_json, parse_review, prepare_image
from core.models import User
from core.ports import ReviewerBusy, ReviewerError

GOOD_JSON = """{"is_food": true, "dish_name": "Poha", "cuisine": "Maharashtrian", "score": 6,
"summary": "Light breakfast.", "whats_good": ["Light"], "add": [{"item": "Peanuts", "why": "protein"}],
"est_calories": 300, "est_protein_g": 6, "nutrition_note": "Low protein.", "plating_tip": "Add lemon.",
"confidence": "high"}"""


def jpeg(size: tuple[int, int] = (100, 50), mode: str = "RGB", exif_orientation: int | None = None) -> bytes:
    img = Image.new(mode, size)
    out = io.BytesIO()
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        img.save(out, format="JPEG", exif=exif)
    else:
        img.save(out, format="PNG" if mode == "RGBA" else "JPEG")
    return out.getvalue()


def decode(data_url: str) -> Image.Image:
    assert data_url.startswith("data:image/jpeg;base64,")
    return Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1])))


# --- image prep --------------------------------------------------------------

def test_large_image_resized_to_max_edge() -> None:
    img = decode(prepare_image(jpeg((4000, 3000))))
    assert img.size == (1280, 960)
    assert img.format == "JPEG"


def test_exif_rotation_applied() -> None:
    img = decode(prepare_image(jpeg((200, 100), exif_orientation=6)))  # rotate 90°
    assert img.size == (100, 200)


def test_rgba_png_converted_to_rgb_jpeg() -> None:
    assert decode(prepare_image(jpeg(mode="RGBA"))).mode == "RGB"


def test_garbage_image_raises_reviewer_error() -> None:
    with pytest.raises(ReviewerError):
        prepare_image(b"not an image")


# --- parsing -----------------------------------------------------------------

def test_parse_plain_json() -> None:
    review = parse_review(GOOD_JSON)
    assert (review.dish_name, review.score, review.est_calories) == ("Poha", 6, 300)
    assert review.add[0].item == "Peanuts"


@pytest.mark.parametrize(
    "wrapped",
    [f"```json\n{GOOD_JSON}\n```", f"```\n{GOOD_JSON}```", f"Sure! Here it is:\n{GOOD_JSON}\nEnjoy!"],
)
def test_parse_strips_fences_and_prose(wrapped: str) -> None:
    assert parse_review(wrapped).dish_name == "Poha"


@pytest.mark.parametrize("bad", ["", "no json here", "{not: valid}", "[1, 2]", "{\"is_food\": true}"])
def test_parse_rejects_bad_output(bad: str) -> None:
    with pytest.raises(ReviewerError):
        parse_review(bad)


def test_parse_is_lenient_about_types() -> None:
    review = parse_review(
        '{"is_food": "true", "dish_name": "Thali", "score": "11", "est_calories": "600-700 kcal",'
        ' "est_protein_g": "about 20g", "whats_good": "Balanced", "add": ["Salad", {"item": "Curd"}, 5],'
        ' "confidence": "HIGH"}'
    )
    assert review.score == 10
    assert review.est_calories == 650
    assert review.est_protein_g == 20
    assert review.whats_good == ["Balanced"]
    assert [s.item for s in review.add] == ["Salad", "Curd"]
    assert review.confidence == "high"


def test_parse_defaults_for_missing_fields() -> None:
    review = parse_review('{"dish_name": "Idli"}')
    assert review.is_food is True
    assert review.score == 5
    assert review.est_calories is None
    assert review.add == []
    assert review.confidence == "medium"


def test_parse_not_food() -> None:
    assert parse_review('{"is_food": false}').is_food is False


def test_extract_json_takes_outermost_object() -> None:
    assert extract_json('x {"a": {"b": 1}} y') == {"a": {"b": 1}}


# --- prompt ------------------------------------------------------------------

def profile() -> User:
    return User(name="Asha", goal="build_muscle", diet="jain", avoid="peanuts", conditions="PCOS",
                activity="high", age=26, height_cm=165, weight_kg=Decimal("58"))


def test_profile_description_has_constraints() -> None:
    text = describe_profile(profile())
    for expected in ("build muscle", "jain", "peanuts", "PCOS", "26 y, 165 cm, 58 kg"):
        assert expected in text


def test_messages_include_image_and_context() -> None:
    messages = build_messages("data:image/jpeg;base64,AAA", profile(), [], "Logged as lunch.")
    assert messages[0]["role"] == "system" and "JSON" in messages[0]["content"]
    text, image = messages[1]["content"]
    assert "Nothing logged yet today" in text["text"] and "Logged as lunch." in text["text"]
    assert image["image_url"]["url"] == "data:image/jpeg;base64,AAA"


# --- API calls & retries -----------------------------------------------------

def rate_limit_error(retry_after: str | None = None) -> groq.RateLimitError:
    headers = {"retry-after": retry_after} if retry_after else {}
    response = httpx.Response(429, headers=headers, request=httpx.Request("POST", "https://x/chat"))
    return groq.RateLimitError("rate limited", response=response, body=None)


def server_error() -> groq.InternalServerError:
    response = httpx.Response(500, request=httpx.Request("POST", "https://x/chat"))
    return groq.InternalServerError("boom", response=response, body=None)


def completion(content: str) -> Any:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=2100, completion_tokens=200),
    )


@dataclass
class FakeClient:
    outcomes: list[Any]
    requests: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return completion(outcome)


def make(outcomes: list[Any], effort: str = "none") -> tuple[GroqReviewer, FakeClient, list[float]]:
    client = FakeClient(outcomes)
    sleeps: list[float] = []
    return GroqReviewer(client, "test-model", effort, sleep=sleeps.append), client, sleeps


def test_request_shape() -> None:
    reviewer, client, _ = make([GOOD_JSON])
    review = reviewer.review(jpeg(), profile(), [], None)
    assert review.dish_name == "Poha"
    req = client.requests[0]
    assert req["model"] == "test-model"
    assert req["response_format"] == {"type": "json_object"}
    assert req["reasoning_effort"] == "none"
    assert req["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert reviewer.last_raw == GOOD_JSON


def test_empty_reasoning_effort_not_sent() -> None:
    reviewer, client, _ = make([GOOD_JSON], effort="")
    reviewer.review(jpeg(), profile(), [], None)
    assert "reasoning_effort" not in client.requests[0]


def test_retries_rate_limit_then_succeeds() -> None:
    reviewer, client, sleeps = make([rate_limit_error(), rate_limit_error("1.5"), GOOD_JSON])
    assert reviewer.review(jpeg(), profile(), [], None).dish_name == "Poha"
    assert sleeps == [3.0, 1.5]


def test_rate_limit_three_times_is_busy() -> None:
    reviewer, _, sleeps = make([rate_limit_error()] * 3)
    with pytest.raises(ReviewerBusy):
        reviewer.review(jpeg(), profile(), [], None)
    assert len(sleeps) == 2


def test_long_retry_after_is_busy_without_waiting() -> None:
    reviewer, _, sleeps = make([rate_limit_error("3600")])
    with pytest.raises(ReviewerBusy):
        reviewer.review(jpeg(), profile(), [], None)
    assert sleeps == []


def test_other_api_errors_are_reviewer_errors() -> None:
    reviewer, _, _ = make([server_error()])
    with pytest.raises(ReviewerError) as info:
        reviewer.review(jpeg(), profile(), [], None)
    assert not isinstance(info.value, ReviewerBusy)


def test_from_settings_uses_sdk_default_url_when_blank() -> None:
    reviewer = GroqReviewer.from_settings(base_url="", api_key="k", model="m", reasoning_effort="")
    assert str(reviewer.client.base_url).rstrip("/") == "https://api.groq.com"
