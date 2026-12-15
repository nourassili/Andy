from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from andy.llm import LLM, parse_intent, reply_is_acceptable
from andy.parser import parse_message
from tests.helpers import TemplateLLM, make_bot

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=NY)


@pytest.mark.parametrize(
    ("text", "cents", "note"),
    [
        ("14 ramen", 1400, "ramen"),
        ("coffee 6.50", 650, "coffee"),
        ("$6.50 latte", 650, "latte"),
        ("6.5 coffee", 650, "coffee"),
        ("14", 1400, ""),
        ("  coffee   6.50  ", 650, "coffee"),
        ("14 ramen.", 1400, "ramen"),
    ],
)
def test_clear_amounts(text, cents, note):
    result = parse_message(text)
    assert result.kind == "log"
    assert result.amount_cents == cents
    assert result.note == note


@pytest.mark.parametrize(
    "text",
    [
        "about 14",
        "around 6.50",
        "Around 6",
        "~14 ramen",
        "maybe 14",
        "14 or 15",
        "2 coffees 6.50",
        "ramen",
        "14.999 ramen",
        "0 coffee",
        "14ish",
        "",
        "hello",
    ],
)
def test_does_not_guess(text):
    result = parse_message(text)
    assert result.kind == "ask"
    assert result.amount_cents is None


def test_buried_amount_is_not_logged_by_the_parser():
    result = parse_message("I paid 14 for ramen")
    assert result.kind == "messy"
    assert result.amount_cents == 1400


def test_hedge_and_two_numbers_do_not_save(tmp_path):
    bot, db = make_bot(tmp_path)
    assert bot.handle(42, "about 14 ramen", now=NOW) is not None
    assert bot.handle(42, "14 or 15", now=NOW) is not None
    assert db.latest_expense() is None


def test_bare_amount_uses_default_note(tmp_path):
    bot, db = make_bot(tmp_path)
    reply = bot.handle(42, "14", now=NOW)
    assert reply == "$86.00 left this week."
    stored = db.latest_expense()
    assert stored is not None
    assert stored.amount_cents == 1400
    assert stored.note == "eating out"


def test_messy_unclear_does_not_save(tmp_path):
    bot, db = make_bot(tmp_path)
    reply = bot.handle(42, "I paid 14 for ramen", now=NOW)
    assert reply == "Was that a spend? Send one amount, like 14 ramen."
    assert db.latest_expense() is None


class ExpenseLLM(TemplateLLM):
    def classify(self, text: str) -> str:
        return "expense"


def test_messy_expense_saves_the_python_amount(tmp_path):
    bot, db = make_bot(tmp_path, llm=ExpenseLLM())
    reply = bot.handle(42, "I paid 14 for ramen", now=NOW)
    assert reply == "$86.00 left this week."
    stored = db.latest_expense()
    assert stored is not None
    assert stored.amount_cents == 1400


def test_intent_ignores_any_amount_the_model_adds():
    assert parse_intent('{"intent":"expense","amount":999}') == "expense"
    assert parse_intent("not json") == "unclear"
    assert parse_intent('{"intent":"guess"}') == "unclear"


def test_llm_without_a_key_uses_the_template_and_does_not_guess():
    llm = LLM(api_key="", model="")
    template = "$86.00 left this week."
    assert (
        llm.word_left(
            left_cents=8600,
            spent_cents=1400,
            budget_cents=10000,
            amount_cents=1400,
            note="ramen",
            category="eating out and cafes",
            template=template,
        )
        == template
    )
    assert llm.classify("I paid 14 for ramen") == "unclear"


def test_reply_accepts_only_supplied_amounts():
    allowed = [8600, 1400, 10000]
    assert reply_is_acceptable("$86.00 left this week.", allowed, [8600])
    assert reply_is_acceptable("Ramen logged. $86 left this week.", allowed, [8600])
    assert reply_is_acceptable(
        "-$10.00 left this week.",
        [-1000, 11000, 10000],
        [-1000],
    )
    assert not reply_is_acceptable("You have $50.00 left.", allowed, [8600])
    assert not reply_is_acceptable("$86.00 left, was $40.00", allowed, [8600])
    assert not reply_is_acceptable("$86.00 left 🎉", allowed, [8600])
    assert not reply_is_acceptable("$86.00 left\ntoday", allowed, [8600])
    assert not reply_is_acceptable("Nice week so far.", allowed, [8600])
    long = "$86.00 " + ("left " * 40)
    assert len(long) > 160
    assert not reply_is_acceptable(long, allowed, [8600])
    assert not reply_is_acceptable("$86.999 left", allowed, [8600])


class WrongLLM(TemplateLLM):
    def word_left(self, *, template: str, **kwargs) -> str:
        return "You only have $1.00 left."


class EmojiLLM(TemplateLLM):
    def word_left(self, *, template: str, **kwargs) -> str:
        return "$86.00 left 🎉"


class GoodLLM(TemplateLLM):
    def word_left(self, *, template: str, **kwargs) -> str:
        return "Ramen's in. $86.00 left this week."


class QuotedLLM(TemplateLLM):
    def word_left(self, *, template: str, **kwargs) -> str:
        return '"$86.00 left this week."'


def test_wrong_or_emoji_wording_falls_back_to_the_template(tmp_path):
    now = NOW
    wrong, _db = make_bot(tmp_path / "wrong", llm=WrongLLM())
    assert wrong.handle(42, "14 ramen", now=now) == "$86.00 left this week."
    emoji, _db = make_bot(tmp_path / "emoji", llm=EmojiLLM())
    assert emoji.handle(42, "14 ramen", now=now) == "$86.00 left this week."
    good, _db = make_bot(tmp_path / "good", llm=GoodLLM())
    assert good.handle(42, "14 ramen", now=now) == "Ramen's in. $86.00 left this week."
    quoted, _db = make_bot(tmp_path / "quoted", llm=QuotedLLM())
    assert quoted.handle(42, "14 ramen", now=now) == "$86.00 left this week."
