"""Find one unambiguous amount. Never invent one."""

from __future__ import annotations

import re
from dataclasses import dataclass

from andy.money import cents_from_amount

ASK_PLAIN = "Send one amount, like 14 ramen."
ASK_UNCLEAR = "I couldn't tell the amount. Send one number, like 14 ramen."
ASK_EXACT = "Send the exact amount, like 14 ramen."

_HEDGE = re.compile(
    r"\b(?:about|around|roughly|maybe|approximately)\b|~",
    re.IGNORECASE,
)
_MONEY = re.compile(
    r"(?<![A-Za-z\d.])(?P<raw>\$?\s*\d+(?:\.\d+)?)(?![A-Za-z\d.])"
)
_CLEAN_AMOUNT = re.compile(r"\d+(?:\.\d{1,2})?")


@dataclass(frozen=True)
class ParseResult:
    kind: str
    amount_cents: int | None = None
    note: str = ""
    question: str = ""


def parse_message(text: str) -> ParseResult:
    """Return log, ask, or messy.

    log: the amount sits at the start or the end, and it is the only amount.
    ask: there is nothing to save. amount_cents is always None.
    messy: one amount is buried in a sentence. The cents are Python's, and
    the caller must confirm it is a spend before saving.
    """
    cleaned = text.strip()
    cleaned = re.sub(r"[.!?]+$", "", cleaned).strip()
    if not cleaned:
        return ParseResult("ask", question=ASK_PLAIN)
    if _HEDGE.search(cleaned):
        return ParseResult("ask", question=ASK_EXACT)

    parsed: list[tuple[re.Match[str], int]] = []
    for match in _MONEY.finditer(cleaned):
        body = re.sub(r"[\s$]", "", match.group("raw"))
        if _CLEAN_AMOUNT.fullmatch(body) is None:
            return ParseResult("ask", question=ASK_UNCLEAR)
        cents = cents_from_amount(body)
        if cents <= 0:
            return ParseResult("ask", question=ASK_UNCLEAR)
        parsed.append((match, cents))

    if len(parsed) == 0:
        return ParseResult("ask", question=ASK_PLAIN)
    if len(parsed) > 1:
        return ParseResult("ask", question=ASK_UNCLEAR)

    match, cents = parsed[0]
    before = cleaned[: match.start()].strip()
    after = cleaned[match.end() :].strip()
    note = re.sub(r"\s+", " ", f"{before} {after}").strip(" .,")
    if before and after:
        return ParseResult("messy", amount_cents=cents, note=note)
    return ParseResult("log", amount_cents=cents, note=note)
