"""Cents, week bounds, and budget math. No model calls."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo


def cents_from_amount(body: str) -> int:
    """Convert a decimal dollar string such as '6.50' into integer cents."""
    amount = (Decimal(body) * Decimal(100)).quantize(Decimal("1"))
    return int(amount)


def format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    absolute = abs(cents)
    return f"{sign}${absolute // 100}.{absolute % 100:02d}"


def left_cents(budget_cents: int, spent_cents: int) -> int:
    return budget_cents - spent_cents


def to_iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("expected an aware datetime")
    utc = moment.astimezone(timezone.utc).replace(microsecond=0)
    return utc.isoformat()


def from_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("expected an aware datetime")
    return parsed


def week_bounds(moment: datetime, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Monday 00:00 inclusive through the next Monday 00:00 exclusive, in tz.

    Bounds follow the local calendar. A daylight-saving week is 167 or 169
    hours, not a fixed 168-hour span.
    """
    if moment.tzinfo is None:
        raise ValueError("expected an aware datetime")
    local = moment.astimezone(tz)
    monday = local.date() - timedelta(days=local.weekday())
    start = _at_midnight(monday.year, monday.month, monday.day, tz)
    nxt = monday + timedelta(days=7)
    end = _at_midnight(nxt.year, nxt.month, nxt.day, tz)
    return start, end


def in_week(moment: datetime, now: datetime, tz: ZoneInfo) -> bool:
    start, end = week_bounds(now, tz)
    local = moment.astimezone(tz)
    return start <= local < end


def add_calendar_days(moment: datetime, days: int, tz: ZoneInfo) -> datetime:
    """Add calendar days in tz, keeping the local clock time."""
    if moment.tzinfo is None:
        raise ValueError("expected an aware datetime")
    local = moment.astimezone(tz)
    target = local.date() + timedelta(days=days)
    return datetime(
        target.year,
        target.month,
        target.day,
        local.hour,
        local.minute,
        local.second,
        tzinfo=tz,
    )


def _at_midnight(year: int, month: int, day: int, tz: ZoneInfo) -> datetime:
    return datetime(year, month, day, 0, 0, tzinfo=tz)
