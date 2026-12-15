"""Wording and messy-sentence classification. Never decides an amount."""

from __future__ import annotations

import json
import re
from typing import Iterable

from andy.money import format_cents

_MAX_CHARS = 160
_DOLLAR = re.compile(
    r"(?<![\d.])(-?)\$(\d[\d,]*)(?:\.(\d{1,2}))?(?![\d.])"
)
_BARE = re.compile(r"(?<![\d.$])(-?)(\d+)\.(\d{1,2})(?![\d.])")
_LONG_DECIMAL = re.compile(r"\d+\.\d{3,}")

_WORD_SYSTEM = (
    "You write one short Telegram message for a personal spending coach. "
    "Tone: warm, direct, a little funny, never shaming. "
    "Under 160 characters. No emoji. One line. "
    "Use only the dollar amounts you are given. Do not calculate or invent numbers."
)
_CLASSIFY_SYSTEM = (
    "You decide if a message is logging a personal spend. "
    'Reply with JSON only: {"intent":"expense"} or {"intent":"not_expense"} '
    'or {"intent":"unclear"}. '
    "Do not include an amount. Do not calculate. If unsure, use unclear."
)


class LLM:
    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model

    def __repr__(self) -> str:
        state = "configured" if self.api_key and self.model else "unconfigured"
        return f"LLM({state})"

    def classify(self, text: str) -> str:
        """Return expense, not_expense, or unclear. Does not read an amount."""
        if not self.api_key or not self.model:
            return "unclear"
        try:
            raw = self._complete(_CLASSIFY_SYSTEM, text)
        except Exception:
            return "unclear"
        return parse_intent(raw)

    def word_left(
        self,
        *,
        left_cents: int,
        spent_cents: int,
        budget_cents: int,
        amount_cents: int,
        note: str,
        category: str,
        template: str,
    ) -> str:
        if not self.api_key or not self.model:
            return template
        left = format_cents(left_cents)
        prompt = (
            f"Budget category: {category}\n"
            f"This purchase: {format_cents(amount_cents)} ({note})\n"
            f"Spent this week: {format_cents(spent_cents)}\n"
            f"Budget: {format_cents(budget_cents)}\n"
            f"Left this week: {left}\n"
            "Tell them what is left this week. "
            f"Include this exact amount: {left}"
        )
        try:
            text = normalize_reply(self._complete(_WORD_SYSTEM, prompt))
        except Exception:
            return template
        allowed = [left_cents, spent_cents, budget_cents, amount_cents]
        if not reply_is_acceptable(text, allowed, required_cents=[left_cents]):
            return template
        return text

    def _complete(self, system: str, user: str) -> str:
        import anthropic

        client = anthropic.Anthropic(api_key=self.api_key)
        message = client.messages.create(
            model=self.model,
            max_tokens=120,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        parts: list[str] = []
        for block in message.content:
            if getattr(block, "type", None) != "text":
                raise ValueError("unexpected content")
            parts.append(block.text)
        return "".join(parts).strip()


def parse_intent(raw: str) -> str:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return "unclear"
    if not isinstance(data, dict):
        return "unclear"
    intent = str(data.get("intent", "")).strip().casefold()
    if intent in {"expense", "not_expense", "unclear"}:
        return intent
    return "unclear"


_WRAPS = {'"', "'", "“", "”", "‘", "’"}


def normalize_reply(text: str) -> str:
    cleaned = text.strip()
    if len(cleaned) >= 2 and cleaned[0] in _WRAPS and cleaned[-1] in _WRAPS:
        cleaned = cleaned[1:-1].strip()
    return cleaned


def reply_is_acceptable(
    text: str,
    allowed_cents: Iterable[int],
    required_cents: Iterable[int],
) -> bool:
    """True when the reply is one short line and every amount was supplied.

    The left amount has to appear. A reply with no number, or with a number
    we did not compute, is rejected so the caller can send the template.
    """
    text = normalize_reply(text)
    if text == "" or len(text) > _MAX_CHARS or "\n" in text or "\r" in text:
        return False
    if has_emoji(text):
        return False
    found = extract_money_cents(text)
    if found is None:
        return False
    allowed: set[int] = set()
    for cents in allowed_cents:
        value = int(cents)
        allowed.add(value)
        allowed.add(abs(value))
    if any(cents not in allowed for cents in found):
        return False
    for cents in required_cents:
        value = int(cents)
        if value not in found and abs(value) not in found:
            return False
    return True


def extract_money_cents(text: str) -> list[int] | None:
    """Pull dollar amounts out of a reply. None means the text is malformed."""
    if _LONG_DECIMAL.search(text):
        return None
    dollars = list(_DOLLAR.finditer(text))
    if text.count("$") != len(dollars):
        return None
    found: list[int] = []
    for match in dollars:
        cents = _pieces_to_cents(match.group(1), match.group(2), match.group(3))
        if cents is None:
            return None
        found.append(cents)
    for match in _BARE.finditer(text):
        cents = _pieces_to_cents(match.group(1), match.group(2), match.group(3))
        if cents is None:
            return None
        found.append(cents)
    return found


def has_emoji(text: str) -> bool:
    for char in text:
        code = ord(char)
        if (
            0x1F000 <= code <= 0x1FAFF
            or 0x2600 <= code <= 0x27BF
            or code in {0x200D, 0xFE0F, 0xFE0E}
        ):
            return True
    return False


def _pieces_to_cents(sign: str, number: str, frac: str | None) -> int | None:
    digits = _plain_digits(number)
    if digits is None:
        return None
    if frac is None:
        cents = int(digits) * 100
    elif len(frac) == 1:
        cents = int(digits) * 100 + int(frac) * 10
    else:
        cents = int(digits) * 100 + int(frac)
    return -cents if sign == "-" else cents


def _plain_digits(number: str) -> str | None:
    if "," not in number:
        return number if number.isdigit() else None
    parts = number.split(",")
    if not 1 <= len(parts[0]) <= 3 or not parts[0].isdigit():
        return None
    if any(len(part) != 3 or not part.isdigit() for part in parts[1:]):
        return None
    return "".join(parts)
