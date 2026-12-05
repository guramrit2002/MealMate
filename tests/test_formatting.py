from core.formatting import MAX_LEN, clean, format_review
from core.ports import Suggestion

from .fakes import sample_review


def test_approx_label_on_nutrition() -> None:
    text = format_review(sample_review(), "lunch")
    assert "approx. 550 kcal · 18 g protein" in text


def test_missing_numbers_omitted() -> None:
    text = format_review(sample_review(est_calories=None, est_protein_g=None, nutrition_note=""), "lunch")
    assert "kcal" not in text and "📊" not in text


def test_low_confidence_flagged() -> None:
    assert "rough" in format_review(sample_review(confidence="low"), "snack")


def test_lists_capped_at_three() -> None:
    review = sample_review(whats_good=[f"g{i}" for i in range(6)], add=[Suggestion(f"a{i}", "") for i in range(6)])
    text = format_review(review, "dinner")
    assert "g2" in text and "g3" not in text
    assert "a2" in text and "a3" not in text


def test_markup_chars_from_llm_stripped() -> None:
    text = format_review(sample_review(dish_name="*Dal* _tadka_"), "lunch")
    assert text.startswith("*Dal tadka* · 7/10")
    assert clean("a`b*c_d") == "abc d"


def test_very_long_review_truncated() -> None:
    text = format_review(sample_review(summary="x " * 5000), "breakfast")
    assert len(text) <= MAX_LEN
    assert text.endswith('Logged as Breakfast · reply "lunch" to change')
