"""Review / day → chat text (core markup: *bold*, _italic_, "• " bullets)."""

from datetime import datetime

from .models import Meal
from .ports import Review

MAX_LEN = 4000  # WhatsApp limit is 4096; leave headroom for adapter escaping
MAX_ITEMS = 3

_ALTERNATIVE = {"breakfast": "lunch", "lunch": "dinner", "snack": "dinner", "dinner": "lunch"}


def meal_label(meal_type: str) -> str:
    return str(Meal.MealType(meal_type).label)


def clean(text: str) -> str:
    """Strip characters that would collide with our markup."""
    return " ".join(text.replace("*", "").replace("_", " ").replace("`", "").split())


def nutrition_line(calories: int | None, protein_g: int | None) -> str:
    parts = []
    if calories is not None:
        parts.append(f"{calories} kcal")
    if protein_g is not None:
        parts.append(f"{protein_g} g protein")
    return "approx. " + " · ".join(parts) if parts else ""


def format_review(review: Review, meal_type: str) -> str:
    lines = [f"*{clean(review.dish_name) or 'Your meal'}* · {review.score}/10"]
    if review.summary:
        lines.append(clean(review.summary))

    if review.whats_good:
        lines += ["", "✅ *What's good*"]
        lines += [f"• {clean(g)}" for g in review.whats_good[:MAX_ITEMS]]

    if review.add:
        lines += ["", "➕ *Add*"]
        lines += [
            f"• *{clean(s.item)}*" + (f" — {clean(s.why)}" if s.why else "")
            for s in review.add[:MAX_ITEMS]
        ]

    nutrition = nutrition_line(review.est_calories, review.est_protein_g)
    if nutrition or review.nutrition_note:
        lines += ["", "📊 " + " — ".join(p for p in (nutrition, clean(review.nutrition_note)) if p)]
    if review.confidence == "low":
        lines.append("_Hard to see clearly, so these numbers are rough._")

    if review.plating_tip:
        lines += ["", f"🍽️ _{clean(review.plating_tip)}_"]

    footer = f'Logged as {meal_label(meal_type)} · reply "{_ALTERNATIVE[meal_type]}" to change'
    body = "\n".join(lines)
    if len(body) + len(footer) + 2 > MAX_LEN:
        body = body[: MAX_LEN - len(footer) - 3].rstrip() + "…"
    return f"{body}\n\n{footer}"


def format_day(title: str, meals: list[Meal], local: datetime) -> str:
    """A day's meals with per-meal and total estimates (used by `today` and the nightly summary)."""
    lines = [f"*{title}* · {local:%a %d %b}"]
    for meal in meals:
        parts = [f"*{meal_label(meal.meal_type)}* — {meal.dish_name or 'meal'}"]
        if meal.score:
            parts.append(f"{meal.score}/10")
        if nutrition := nutrition_line(meal.est_calories, meal.est_protein_g):
            parts.append(nutrition)
        lines.append("• " + " · ".join(parts))
    calories = sum(m.est_calories or 0 for m in meals)
    protein = sum(m.est_protein_g or 0 for m in meals)
    lines += ["", f"*Total* {nutrition_line(calories, protein)}"]
    return "\n".join(lines)
