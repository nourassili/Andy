from datetime import date, datetime
from zoneinfo import ZoneInfo

from andy.db import PAUSE_UNTIL
from andy.money import from_iso
from tests.helpers import make_bot

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=NY)


def test_undo_removes_only_the_latest_entry(tmp_path):
    bot, db = make_bot(tmp_path)
    first = datetime(2026, 12, 16, 12, tzinfo=NY)
    second = datetime(2026, 12, 16, 13, tzinfo=NY)

    bot.handle(42, "14 ramen", now=first)
    bot.handle(42, "coffee 6.50", now=second)

    reply = bot.handle(42, "/undo", now=second)
    assert reply == "Removed coffee ($6.50). $86.00 left this week."
    latest = db.latest_expense()
    assert latest is not None
    assert latest.note == "ramen"
    assert latest.amount_cents == 1400

    reply = bot.handle(42, "/undo", now=second)
    assert reply == "Removed ramen ($14.00). $100.00 left this week."
    assert db.latest_expense() is None
    assert bot.handle(42, "/undo", now=second) == "Nothing to undo."


def test_undo_at_mention(tmp_path):
    bot, db = make_bot(tmp_path)
    bot.handle(42, "14 ramen", now=NOW)
    bot.handle(42, "/undo@AndyBot", now=NOW)
    assert db.latest_expense() is None


def test_delete_all_waits_for_exact_yes(tmp_path):
    bot, db = make_bot(tmp_path)
    bot.handle(42, "14 ramen", now=NOW)

    prompt = bot.handle(42, "/delete_all", now=NOW)
    assert prompt == "This deletes every expense. Reply yes to confirm."
    assert db.latest_expense() is not None

    assert bot.handle(42, "yeah", now=NOW) == "Delete cancelled."
    assert db.latest_expense() is not None

    bot.handle(42, "/delete_all", now=NOW)
    assert bot.handle(42, "14 ramen", now=NOW) == "Delete cancelled."
    assert db.latest_expense() is not None
    assert db.latest_expense().note == "ramen"

    bot.handle(42, "/delete_all", now=NOW)
    assert bot.handle(42, "Yes", now=NOW) == "All expenses deleted."
    assert db.latest_expense() is None
    assert db.get_meta("pending_delete") is None


def test_delete_cancel_then_a_command_still_runs(tmp_path):
    bot, db = make_bot(tmp_path)
    bot.handle(42, "14 ramen", now=NOW)
    bot.handle(42, "/delete_all", now=NOW)
    reply = bot.handle(42, "/left", now=NOW)
    assert reply == "$14.00 spent of $100.00. $86.00 left."
    assert db.get_meta("pending_delete") is None


def test_pause_stores_seven_calendar_days_and_keeps_expenses(tmp_path):
    bot, db = make_bot(tmp_path)
    now = datetime(2026, 12, 15, 16, 2, tzinfo=NY)
    bot.handle(42, "14 ramen", now=now)

    reply = bot.handle(42, "/pause", now=now)
    assert reply == "Nudges paused until Tue, Dec 22, 4:02 PM ET."
    stored = from_iso(db.get_meta(PAUSE_UNTIL))
    local = stored.astimezone(NY)
    assert local.date() == date(2026, 12, 22)
    assert (local.hour, local.minute) == (16, 2)
    assert db.latest_expense() is not None

    later = datetime(2026, 3, 5, 16, 0, tzinfo=NY)
    bot.handle(42, "/pause", now=later)
    moved = from_iso(db.get_meta(PAUSE_UNTIL)).astimezone(NY)
    assert moved.date() == date(2026, 3, 12)
    assert (moved.hour, moved.minute) == (16, 0)
