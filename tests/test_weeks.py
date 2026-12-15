from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from andy.money import add_calendar_days, in_week, week_bounds
from tests.helpers import make_bot

NY = ZoneInfo("America/New_York")


def test_week_starts_monday_and_ends_before_next_monday():
    monday = datetime(2026, 12, 14, 0, 0, tzinfo=NY)
    just_before = monday - timedelta(seconds=1)
    next_monday = datetime(2026, 12, 21, 0, 0, tzinfo=NY)
    start, end = week_bounds(monday, NY)

    assert start == monday
    assert end == next_monday
    assert start.weekday() == 0
    assert end.weekday() == 0
    assert in_week(monday, monday, NY)
    assert not in_week(just_before, monday, NY)
    assert not in_week(next_monday, monday, NY)
    assert in_week(next_monday - timedelta(seconds=1), monday, NY)


def test_week_uses_new_york_dates_not_utc():
    # 02:00 UTC Monday is still Sunday evening in New York (EST, UTC-5).
    sunday_evening = datetime(2026, 12, 21, 2, 0, tzinfo=timezone.utc)
    monday_midnight = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)

    start, end = week_bounds(sunday_evening, NY)
    assert start.date() == date(2026, 12, 14)
    assert end.date() == date(2026, 12, 21)
    assert in_week(sunday_evening, sunday_evening, NY)
    assert not in_week(sunday_evening, monday_midnight, NY)

    next_start, _next_end = week_bounds(monday_midnight, NY)
    assert next_start.date() == date(2026, 12, 21)


def test_spring_forward_week_is_167_hours():
    moment = datetime(2026, 3, 4, 12, 0, tzinfo=NY)
    start, end = week_bounds(moment, NY)
    assert start.date() == date(2026, 3, 2)
    assert end.date() == date(2026, 3, 9)
    assert _utc_span(start, end) == timedelta(hours=167)


def test_fall_back_week_is_169_hours():
    moment = datetime(2026, 10, 28, 12, 0, tzinfo=NY)
    start, end = week_bounds(moment, NY)
    assert start.date() == date(2026, 10, 26)
    assert end.date() == date(2026, 11, 2)
    assert _utc_span(start, end) == timedelta(hours=169)


def test_ambiguous_fall_back_hour_stays_in_week():
    week_of = datetime(2026, 10, 28, 12, tzinfo=NY)
    first = datetime(2026, 11, 1, 1, 30, tzinfo=NY, fold=0)
    second = datetime(2026, 11, 1, 1, 30, tzinfo=NY, fold=1)
    monday = datetime(2026, 11, 2, 0, 0, tzinfo=NY)

    # The repeated hour is two different UTC instants, both still Sunday.
    assert first.astimezone(timezone.utc) == datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)
    assert second.astimezone(timezone.utc) == datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)
    assert in_week(first, week_of, NY)
    assert in_week(second, week_of, NY)
    assert not in_week(monday, week_of, NY)


def test_sunday_night_is_not_in_mondays_budget(tmp_path):
    bot, _db = make_bot(tmp_path)
    sunday = datetime(2026, 12, 20, 21, 0, tzinfo=NY)
    monday = datetime(2026, 12, 21, 0, 30, tzinfo=NY)

    bot.handle(42, "14 ramen", now=sunday)

    assert bot.handle(42, "/left", now=sunday) == (
        "$14.00 spent of $100.00. $86.00 left."
    )
    assert bot.handle(42, "/left", now=monday) == (
        "$0.00 spent of $100.00. $100.00 left."
    )


def test_spring_forward_sunday_stays_in_that_week(tmp_path):
    bot, _db = make_bot(tmp_path)
    sunday = datetime(2026, 3, 8, 18, 0, tzinfo=NY)
    thursday = datetime(2026, 3, 5, 12, 0, tzinfo=NY)
    next_monday = datetime(2026, 3, 9, 0, 30, tzinfo=NY)

    bot.handle(42, "8 brunch", now=sunday)

    assert bot.handle(42, "/left", now=thursday) == (
        "$8.00 spent of $100.00. $92.00 left."
    )
    assert bot.handle(42, "/left", now=next_monday) == (
        "$0.00 spent of $100.00. $100.00 left."
    )


def test_fall_back_hour_counts_in_that_week(tmp_path):
    bot, db = make_bot(tmp_path)
    second = datetime(2026, 11, 1, 1, 30, tzinfo=NY, fold=1)
    noon = datetime(2026, 11, 1, 12, 0, tzinfo=NY)

    bot.handle(42, "9 diner", now=second)

    stored = db.latest_expense()
    assert stored is not None
    assert stored.created_at == datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)
    assert bot.handle(42, "/left", now=noon) == (
        "$9.00 spent of $100.00. $91.00 left."
    )


def test_pause_keeps_wall_clock_across_spring_forward():
    start = datetime(2026, 3, 5, 16, 0, tzinfo=NY)
    until = add_calendar_days(start, 7, NY)
    assert until.date() == date(2026, 3, 12)
    assert (until.hour, until.minute) == (16, 0)
    # Clocks spring forward in between, so seven local days are 167 hours.
    assert _utc_span(start, until) == timedelta(hours=167)


def _utc_span(start: datetime, end: datetime) -> timedelta:
    return end.astimezone(timezone.utc) - start.astimezone(timezone.utc)
