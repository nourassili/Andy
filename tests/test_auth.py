from datetime import datetime
from zoneinfo import ZoneInfo

import logging

from andy.bot import is_allowed
from andy.main import _RedactSecrets, redact_secrets
from tests.helpers import make_bot

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=NY)


def test_is_allowed_matches_only_the_configured_id():
    assert is_allowed(42, 42)
    assert not is_allowed(43, 42)
    assert not is_allowed(None, 42)


def test_other_users_are_ignored_and_write_nothing(tmp_path):
    bot, db = make_bot(tmp_path, user_id=42)

    assert bot.handle(99, "14 ramen", now=NOW) is None
    assert bot.handle(None, "14 ramen", now=NOW) is None
    assert bot.handle(99, "/left", now=NOW) is None
    assert bot.handle(99, "/undo", now=NOW) is None
    assert bot.handle(99, "/week", now=NOW) is None
    assert bot.handle(99, "/pause", now=NOW) is None
    assert bot.handle(99, "/delete_all", now=NOW) is None
    assert bot.handle(99, "yes", now=NOW) is None

    assert db.latest_expense() is None
    assert db.get_meta("pending_delete") is None
    assert db.get_meta("pause_until") is None


def test_allowed_user_can_log(tmp_path):
    bot, db = make_bot(tmp_path, user_id=42)
    reply = bot.handle(42, "14 ramen", now=NOW)
    assert reply == "$86.00 left this week."
    stored = db.latest_expense()
    assert stored is not None
    assert stored.amount_cents == 1400
    assert stored.note == "ramen"


def test_log_lines_do_not_keep_tokens():
    leaked = (
        "HTTP Request: POST https://api.telegram.org/bot123456:ABC-secret/getUpdates "
        "sk-ant-api03-supersecret"
    )
    redacted = redact_secrets(leaked)
    assert "ABC-secret" not in redacted
    assert "supersecret" not in redacted
    assert "<redacted>" in redacted

    record = logging.LogRecord(
        name="httpx",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="POST https://api.telegram.org/bot123:SECRET/getUpdates",
        args=(),
        exc_info=None,
    )
    assert _RedactSecrets().filter(record) is True
    assert "SECRET" not in record.getMessage()


def test_unknown_command_is_not_saved_as_a_spend(tmp_path):
    bot, db = make_bot(tmp_path)
    reply = bot.handle(42, "/start", now=NOW)
    assert reply == "Unknown command. Try /left, /undo, /week, /pause, or /delete_all."
    assert db.latest_expense() is None
