"""Auth gate, commands, and expense replies."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol

from andy.config import Settings
from andy.db import PAUSE_UNTIL, PENDING_DELETE, Database
from andy.llm import normalize_reply, reply_is_acceptable
from andy.money import add_calendar_days, format_cents, left_cents, to_iso, week_bounds
from andy.parser import parse_message

_DEFAULT_NOTE = "eating out"
_NOT_A_SPEND = "Was that a spend? Send one amount, like 14 ramen."
_UNKNOWN = "Unknown command. Try /left, /undo, /week, /pause, or /delete_all."
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


class WordingModel(Protocol):
    def classify(self, text: str) -> str: ...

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
    ) -> str: ...


def is_allowed(user_id: int | None, allowed_user_id: int) -> bool:
    return user_id is not None and user_id == allowed_user_id


class AndyBot:
    def __init__(self, settings: Settings, db: Database, llm: WordingModel):
        self.settings = settings
        self.db = db
        self.llm = llm

    def handle(
        self,
        user_id: int | None,
        text: str,
        now: datetime | None = None,
    ) -> str | None:
        """Reply text, or None when the sender is not the configured user."""
        if not is_allowed(user_id, self.settings.telegram_user_id):
            return None
        moment = _aware(now)
        body = text.strip()
        if not body:
            return None

        command, _rest = _split_command(body)
        if self.db.get_meta(PENDING_DELETE) == "1":
            if command is None and body.casefold() == "yes":
                self.db.delete_all_expenses()
                self.db.delete_meta(PENDING_DELETE)
                return "All expenses deleted."
            self.db.delete_meta(PENDING_DELETE)
            if command is None:
                return "Delete cancelled."

        if command is not None:
            return self._command(command, moment)
        return self._expense(body, moment)

    def _command(self, command: str, now: datetime) -> str:
        if command == "/left":
            return self._left_text(now)
        if command == "/undo":
            return self._undo(now)
        if command == "/week":
            return self._week_text(now)
        if command == "/pause":
            return self._pause(now)
        if command == "/delete_all":
            self.db.set_meta(PENDING_DELETE, "1")
            return "This deletes every expense. Reply yes to confirm."
        return _UNKNOWN

    def _expense(self, text: str, now: datetime) -> str:
        parsed = parse_message(text)
        if parsed.kind == "ask" or parsed.amount_cents is None:
            return parsed.question or _NOT_A_SPEND
        if parsed.kind == "messy":
            try:
                intent = self.llm.classify(text)
            except Exception:
                intent = "unclear"
            if intent != "expense":
                return _NOT_A_SPEND
        elif parsed.kind != "log":
            return parsed.question or _NOT_A_SPEND
        note = parsed.note or _DEFAULT_NOTE
        self.db.add_expense(parsed.amount_cents, note, now)
        return self._word_left(now, parsed.amount_cents, note)

    def _word_left(self, now: datetime, amount_cents: int, note: str) -> str:
        spent, remaining = self._totals(now)
        template = f"{format_cents(remaining)} left this week."
        budget = self.settings.weekly_budget_cents
        try:
            worded = self.llm.word_left(
                left_cents=remaining,
                spent_cents=spent,
                budget_cents=budget,
                amount_cents=amount_cents,
                note=note,
                category=self.settings.category,
                template=template,
            )
        except Exception:
            return template
        worded = normalize_reply(worded)
        allowed = [remaining, spent, budget, amount_cents]
        if not reply_is_acceptable(worded, allowed, required_cents=[remaining]):
            return template
        return worded

    def _left_text(self, now: datetime) -> str:
        spent, remaining = self._totals(now)
        budget = self.settings.weekly_budget_cents
        return (
            f"{format_cents(spent)} spent of {format_cents(budget)}. "
            f"{format_cents(remaining)} left."
        )

    def _week_text(self, now: datetime) -> str:
        start, end = week_bounds(now, self.settings.timezone)
        rows = self.db.expenses_between(start, end)
        spent = sum(row.amount_cents for row in rows)
        remaining = left_cents(self.settings.weekly_budget_cents, spent)
        lines = ["This week"]
        if not rows:
            lines.append("No expenses yet.")
        else:
            for row in rows:
                lines.append(f"{row.note} {format_cents(row.amount_cents)}")
        lines.append(
            f"Spent {format_cents(spent)} of {format_cents(self.settings.weekly_budget_cents)}."
        )
        lines.append(f"Left {format_cents(remaining)}.")
        return "\n".join(lines)

    def _undo(self, now: datetime) -> str:
        latest = self.db.latest_expense()
        if latest is None:
            return "Nothing to undo."
        self.db.delete_expense(latest.id)
        _spent, remaining = self._totals(now)
        return (
            f"Removed {latest.note} ({format_cents(latest.amount_cents)}). "
            f"{format_cents(remaining)} left this week."
        )

    def _pause(self, now: datetime) -> str:
        until = add_calendar_days(now, 7, self.settings.timezone)
        self.db.set_meta(PAUSE_UNTIL, to_iso(until))
        local = until.astimezone(self.settings.timezone)
        return f"Nudges paused until {_format_stamp(local)}."

    def _totals(self, now: datetime) -> tuple[int, int]:
        start, end = week_bounds(now, self.settings.timezone)
        rows = self.db.expenses_between(start, end)
        spent = sum(row.amount_cents for row in rows)
        return spent, left_cents(self.settings.weekly_budget_cents, spent)


def _aware(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now


def _split_command(text: str) -> tuple[str | None, str]:
    if not text.startswith("/"):
        return None, text
    token, _, rest = text.partition(" ")
    name = token.split("@", 1)[0].casefold()
    return name, rest.strip()


def _format_stamp(moment: datetime) -> str:
    hour = moment.hour % 12 or 12
    ampm = "AM" if moment.hour < 12 else "PM"
    weekday = _WEEKDAYS[moment.weekday()]
    month = _MONTHS[moment.month - 1]
    return f"{weekday}, {month} {moment.day}, {hour}:{moment.minute:02d} {ampm} ET"
