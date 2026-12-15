from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from andy.config import load_settings
from andy.money import cents_from_amount, format_cents, left_cents
from tests.helpers import make_bot

NY = ZoneInfo("America/New_York")
PROJECT = Path(__file__).resolve().parents[1]


def test_cents_and_formatting():
    assert cents_from_amount("14") == 1400
    assert cents_from_amount("6.50") == 650
    assert cents_from_amount("6.5") == 650
    assert format_cents(650) == "$6.50"
    assert format_cents(1400) == "$14.00"
    assert format_cents(0) == "$0.00"
    assert format_cents(-1000) == "-$10.00"


def test_left_is_budget_minus_spent():
    assert left_cents(10000, 2050) == 7950


def test_overspend_is_negative():
    assert left_cents(10000, 11000) == -1000


def test_only_this_week_counts(tmp_path):
    bot, db = make_bot(tmp_path)
    last_week = datetime(2026, 12, 13, 12, 0, tzinfo=NY)
    this_week = datetime(2026, 12, 14, 12, 0, tzinfo=NY)
    now = datetime(2026, 12, 16, 15, 0, tzinfo=NY)

    bot.handle(42, "10 bagel", now=last_week)
    bot.handle(42, "14 ramen", now=this_week)
    bot.handle(42, "coffee 6.50", now=now)

    reply = bot.handle(42, "/left", now=now)
    assert reply == "$20.50 spent of $100.00. $79.50 left."
    week = bot.handle(42, "/week", now=now)
    assert "bagel" not in week
    assert "ramen $14.00" in week
    assert "coffee $6.50" in week
    assert "Spent $20.50 of $100.00." in week
    assert "Left $79.50." in week

    stored = db.latest_expense()
    assert stored is not None
    assert isinstance(stored.amount_cents, int)
    assert stored.amount_cents == 650


def test_overspend_reply(tmp_path):
    bot, _db = make_bot(tmp_path)
    now = datetime(2026, 12, 16, 15, 0, tzinfo=NY)
    bot.handle(42, "60 dinner", now=now)
    bot.handle(42, "50 lunch", now=now)
    assert bot.handle(42, "/left", now=now) == (
        "$110.00 spent of $100.00. -$10.00 left."
    )


def test_empty_week(tmp_path):
    bot, _db = make_bot(tmp_path)
    now = datetime(2026, 12, 16, 15, 0, tzinfo=NY)
    assert bot.handle(42, "/left", now=now) == (
        "$0.00 spent of $100.00. $100.00 left."
    )
    assert bot.handle(42, "/week", now=now) == (
        "This week\n"
        "No expenses yet.\n"
        "Spent $0.00 of $100.00.\n"
        "Left $100.00."
    )


def test_config_file_holds_the_budget_and_quiet_hours():
    settings = load_settings(
        root=PROJECT,
        environ={
            "TELEGRAM_BOT_TOKEN": "token",
            "TELEGRAM_USER_ID": "42",
        },
    )
    assert settings.category == "eating out and cafes"
    assert settings.weekly_budget_cents == 10000
    assert settings.timezone.key == "America/New_York"
    assert settings.quiet_start == time(21, 0)
    assert settings.quiet_end == time(9, 0)
    assert settings.max_proactive_per_week == 3
    assert settings.telegram_user_id == 42
    assert "token" not in repr(settings)
