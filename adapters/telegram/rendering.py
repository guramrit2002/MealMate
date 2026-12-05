"""Core markup → Telegram HTML, and button layout. Pure functions, no network."""

import html
import re

from core.messages import Button

_CODE = re.compile(r"`([^`\n]+)`")
_BOLD = re.compile(r"\*([^*\n]+)\*")
_ITALIC = re.compile(r"(?<!\w)_([^_\n]+)_(?!\w)")

MAX_ROW_LABELS = 3
LONG_LABEL = 14  # labels longer than this get a row of their own


def to_html(text: str) -> str:
    """`*bold*` → <b>, `_italic_` → <i>, `` `code` `` → <code>; everything else escaped."""
    out = html.escape(text, quote=False)
    out = _CODE.sub(r"<code>\1</code>", out)
    out = _BOLD.sub(r"<b>\1</b>", out)
    return _ITALIC.sub(r"<i>\1</i>", out)


def keyboard_rows(buttons: list[Button]) -> list[list[Button]]:
    rows: list[list[Button]] = []
    for button in buttons:
        long = len(button.label) > LONG_LABEL
        if long or not rows or len(rows[-1]) >= MAX_ROW_LABELS or len(rows[-1][0].label) > LONG_LABEL:
            rows.append([button])
        else:
            rows[-1].append(button)
    return rows


def inline_keyboard_json(buttons: list[Button]) -> dict[str, list[list[dict[str, str]]]]:
    """Bot API `reply_markup` for an inline keyboard (used by the sync channel)."""
    return {
        "inline_keyboard": [
            [{"text": b.label, "callback_data": b.value} for b in row] for row in keyboard_rows(buttons)
        ]
    }
