from decimal import Decimal

import pytest

from core.onboarding import InvalidAnswer, parse_body


@pytest.mark.parametrize(
    "raw",
    ["26, 175cm, 72kg", "26 175 72", "26,175,72", "175cm 72kg 26", "26 1.75m 72 kg", "26yrs 175 cm 72kgs", "72kg 26 175"],
)
def test_parses_common_formats(raw: str) -> None:
    assert parse_body(raw) == {"age": 26, "height_cm": 175, "weight_kg": Decimal("72.0")}


def test_pounds_converted() -> None:
    assert parse_body("30, 180cm, 160lbs")["weight_kg"] == Decimal("72.6")


def test_decimal_weight_kept() -> None:
    assert parse_body("26, 175cm, 72.5kg")["weight_kg"] == Decimal("72.5")


@pytest.mark.parametrize(
    "raw",
    ["", "hello", "26", "26 175", "26 175 72 80", "5 175 72", "26 50 72", "26 175 500", "26.5 175 72"],
)
def test_rejects_bad_input(raw: str) -> None:
    with pytest.raises(InvalidAnswer):
        parse_body(raw)
