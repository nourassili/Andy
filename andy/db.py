"""SQLite storage for expenses and a few bits of bot state."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator

from andy.money import from_iso, to_iso

PAUSE_UNTIL = "pause_until"
PENDING_DELETE = "pending_delete"


@dataclass(frozen=True)
class Expense:
    id: int
    amount_cents: int
    note: str
    created_at: datetime


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY,
                    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS inbound_sms (
                    message_sid TEXT PRIMARY KEY,
                    reply TEXT NOT NULL
                )
                """
            )

    def add_expense(self, amount_cents: int, note: str, created_at: datetime) -> int:
        if amount_cents <= 0:
            raise ValueError("amount_cents must be positive")
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO expenses (amount_cents, note, created_at)
                VALUES (?, ?, ?)
                """,
                (amount_cents, note, to_iso(created_at)),
            )
            return int(cursor.lastrowid)

    def latest_expense(self) -> Expense | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, amount_cents, note, created_at
                FROM expenses
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """
            ).fetchone()
        return None if row is None else _expense(row)

    def expenses_between(self, start: datetime, end: datetime) -> list[Expense]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, amount_cents, note, created_at
                FROM expenses
                WHERE created_at >= ? AND created_at < ?
                ORDER BY created_at ASC, id ASC
                """,
                (to_iso(start), to_iso(end)),
            ).fetchall()
        return [_expense(row) for row in rows]

    def delete_expense(self, expense_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))

    def delete_all_expenses(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM expenses")

    def get_meta(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = ?",
                (key,),
            ).fetchone()
        return None if row is None else str(row["value"])

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def delete_meta(self, key: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM meta WHERE key = ?", (key,))

    def get_inbound_reply(self, message_sid: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT reply FROM inbound_sms WHERE message_sid = ?",
                (message_sid,),
            ).fetchone()
        return None if row is None else str(row["reply"])

    def save_inbound_reply(self, message_sid: str, reply: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO inbound_sms (message_sid, reply)
                VALUES (?, ?)
                ON CONFLICT(message_sid) DO NOTHING
                """,
                (message_sid, reply),
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _expense(row: sqlite3.Row) -> Expense:
    return Expense(
        id=int(row["id"]),
        amount_cents=int(row["amount_cents"]),
        note=str(row["note"]),
        created_at=from_iso(str(row["created_at"])),
    )
