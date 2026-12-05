"""FoodReviewer implementation using the Groq SDK (vision model, JSON mode)."""

import base64
import io
import json
import logging
import re
import time
from typing import Any, Callable

import groq
from PIL import Image, ImageOps, UnidentifiedImageError

from core.models import Meal, User
from core.ports import Review, ReviewerBusy, ReviewerError, Suggestion

logger = logging.getLogger(__name__)

MAX_EDGE = 1280
RETRY_DELAYS = (3.0, 8.0)  # seconds; two retries on 429
MAX_RETRY_WAIT = 30.0  # free tier TPM resets can ask for ~25s

SYSTEM_PROMPT = """\
You are MealMate, a friendly, honest nutrition coach reviewing a photo of someone's meal.
The person reads your reply on a phone: every string must be short and plain.

Diet rules — NEVER suggest a food the person's diet excludes:
- veg: no meat, fish, seafood or eggs (dairy is fine)
- eggetarian: veg plus eggs; no meat or fish
- non veg: anything
- vegan: no meat, fish, eggs, dairy (no milk, curd, paneer, ghee, butter, whey) or honey
- jain: veg, and also no onion, garlic, potato, carrot, beetroot or other root vegetables
Also never suggest anything on their avoid/allergy list, and keep health conditions in mind.

How to review:
- Be specific: name real foods with amounts ("1 bowl curd", "100 g paneer"), not "more protein".
- Fit the cuisine. Indian home food is common: suggest things that go with the dish
  (curd/raita, sprouts, paneer, tofu, salad, roti instead of extra rice), and don't suggest
  another dish of the same kind (no dal with rajma).
- Use today's earlier meals: if protein has been low today, say so; don't repeat earlier advice.
- Score 1-10 for how well this meal fits their goal, not how tasty it looks.
- Calories and protein are rough estimates for the portion visible in the photo.
- If the photo is not food, set "is_food": false and leave the other fields empty.
- Before answering, check every "add" item against the diet rules and avoid list.

Length limits: summary ≤ 15 words; each whats_good point ≤ 8 words; add.item ≤ 6 words;
add.why ≤ 10 words; nutrition_note ≤ 15 words; plating_tip ≤ 15 words.

Reply with ONLY a JSON object, exactly this shape:
{
  "is_food": true,
  "dish_name": "short name, e.g. Rajma chawal",
  "cuisine": "e.g. North Indian",
  "score": 7,
  "summary": "one-line verdict",
  "whats_good": ["1-3 short points"],
  "add": [{"item": "food with amount", "why": "short reason"}],
  "est_calories": 550,
  "est_protein_g": 18,
  "nutrition_note": "one short line on the balance",
  "plating_tip": "one short tip on plating or portions",
  "confidence": "high | medium | low"
}
"add" has 1-3 items. Numbers are integers. No markdown, no text outside the JSON."""


# --- image prep --------------------------------------------------------------

def prepare_image(image_bytes: bytes) -> str:
    """EXIF-rotate, convert to RGB JPEG, cap the long edge; return a base64 data URL."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
            img.thumbnail((MAX_EDGE, MAX_EDGE))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85)
    except (UnidentifiedImageError, OSError) as err:
        raise ReviewerError(f"unreadable image: {err}") from err
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


# --- prompt ------------------------------------------------------------------

def _human(value: str) -> str:
    return value.replace("_", " ") if value else "not given"


def describe_profile(user: User) -> str:
    lines = [
        f"Goal: {_human(user.goal)}",
        f"Diet: {_human(user.diet)}",
        f"Avoids / allergies: {user.avoid or 'nothing'}",
        f"Health conditions: {user.conditions or 'none mentioned'}",
        f"Activity: {_human(user.activity)}",
    ]
    if user.age and user.height_cm and user.weight_kg:
        lines.append(f"Body: {user.age} y, {user.height_cm} cm, {user.weight_kg} kg")
    return "\n".join(lines)


def describe_meals(meals: list[Meal]) -> str:
    if not meals:
        return "Nothing logged yet today."
    rows = []
    for m in meals:
        cal = f"~{m.est_calories} kcal" if m.est_calories is not None else "kcal unknown"
        pro = f"~{m.est_protein_g} g protein" if m.est_protein_g is not None else "protein unknown"
        rows.append(f"- {m.meal_type}: {m.dish_name or 'unknown dish'} ({cal}, {pro})")
    return "\n".join(rows)


def build_messages(image_url: str, profile: User, todays_meals: list[Meal], note: str | None) -> list[dict[str, Any]]:
    context = (
        f"About me:\n{describe_profile(profile)}\n\n"
        f"Earlier today:\n{describe_meals(todays_meals)}\n\n"
        f"This meal: {note or 'no extra info'}\n\n"
        "Review the meal in the photo."
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": context},
                {"type": "image_url", "image_url": {"url": image_url}},
            ],
        },
    ]


# --- response parsing --------------------------------------------------------

_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def extract_json(text: str) -> dict[str, Any]:
    text = _FENCE.sub("", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ReviewerError("no JSON object in response")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as err:
        raise ReviewerError(f"invalid JSON: {err}") from err
    if not isinstance(data, dict):
        raise ReviewerError("JSON is not an object")
    return data


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _int(value: Any) -> int | None:
    """Accept 450, 450.0, "450", "450 kcal", "400-500" (→ midpoint)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return max(0, round(value))
    if isinstance(value, str):
        nums = [float(n) for n in _NUMBER.findall(value)[:2]]
        if nums:
            return max(0, round(sum(nums) / len(nums)))
    return None


def _str_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [s for s in (_str(v) for v in value) if s]


def _suggestions(value: Any) -> list[Suggestion]:
    if not isinstance(value, list):
        value = [value] if value else []
    out = []
    for v in value:
        if isinstance(v, dict) and _str(v.get("item")):
            out.append(Suggestion(item=_str(v["item"]), why=_str(v.get("why"))))
        elif _str(v):
            out.append(Suggestion(item=_str(v), why=""))
    return out


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in {"false", "no", "0", ""}
    return bool(value)


def parse_review(text: str) -> Review:
    data = extract_json(text)
    is_food = _bool(data.get("is_food", True))
    score = _int(data.get("score"))
    confidence = _str(data.get("confidence")).lower()
    review = Review(
        is_food=is_food,
        dish_name=_str(data.get("dish_name")),
        cuisine=_str(data.get("cuisine")),
        score=min(10, max(1, score)) if score is not None else 5,
        summary=_str(data.get("summary")),
        whats_good=_str_list(data.get("whats_good")),
        add=_suggestions(data.get("add")),
        est_calories=_int(data.get("est_calories")),
        est_protein_g=_int(data.get("est_protein_g")),
        nutrition_note=_str(data.get("nutrition_note")),
        plating_tip=_str(data.get("plating_tip")),
        confidence=confidence if confidence in ("high", "medium", "low") else "medium",  # type: ignore[arg-type]
    )
    if is_food and not (review.dish_name or review.summary):
        raise ReviewerError("review has no dish_name or summary")
    return review


# --- the adapter -------------------------------------------------------------

class GroqReviewer:
    def __init__(
        self,
        client: Any,  # groq.Groq or a test double with .chat.completions.create
        model: str,
        reasoning_effort: str = "",
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.client = client
        self.model = model
        self.reasoning_effort = reasoning_effort
        self.sleep = sleep
        self.last_raw: str | None = None  # for try_review

    @classmethod
    def from_settings(cls, base_url: str, api_key: str, model: str, reasoning_effort: str) -> "GroqReviewer":
        # Empty base_url → the SDK default, https://api.groq.com (the SDK adds the path itself).
        client = groq.Groq(base_url=base_url or None, api_key=api_key, max_retries=0, timeout=60)
        return cls(client, model, reasoning_effort)

    def review(self, image_bytes: bytes, profile: User, todays_meals: list[Meal], note: str | None) -> Review:
        messages = build_messages(prepare_image(image_bytes), profile, todays_meals, note)
        kwargs: dict[str, Any] = dict(
            model=self.model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.4,
            max_tokens=800,
        )
        if self.reasoning_effort:
            kwargs["reasoning_effort"] = self.reasoning_effort

        response = self._create_with_retry(kwargs)
        raw: str = response.choices[0].message.content or ""
        self.last_raw = raw
        usage = getattr(response, "usage", None)
        if usage is not None:
            logger.info("review tokens: prompt=%s completion=%s", usage.prompt_tokens, usage.completion_tokens)
        return parse_review(raw)

    def _create_with_retry(self, kwargs: dict[str, Any]) -> Any:
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                return self.client.chat.completions.create(**kwargs)
            except groq.RateLimitError as err:
                if attempt == len(RETRY_DELAYS):
                    raise ReviewerBusy("rate limited") from err
                delay = _retry_after(err) or RETRY_DELAYS[attempt]
                if delay > MAX_RETRY_WAIT:  # e.g. daily quota exhausted
                    raise ReviewerBusy(f"rate limited for {delay:.0f}s") from err
                logger.warning("rate limited, retrying in %.1fs", delay)
                self.sleep(delay)
            except groq.APIStatusError as err:
                raise ReviewerError(f"API error {err.status_code}: {err.message}") from err
            except groq.APIError as err:  # connection errors, timeouts
                raise ReviewerError(f"API error: {err}") from err
        raise AssertionError("unreachable")


def _retry_after(err: groq.RateLimitError) -> float | None:
    try:
        return float(err.response.headers.get("retry-after", ""))
    except (ValueError, AttributeError):
        return None
