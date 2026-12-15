"""Long-polling entrypoint."""

from __future__ import annotations

import logging
import re

from andy.bot import AndyBot
from andy.config import Settings, load_settings
from andy.db import Database
from andy.llm import LLM

_SECRET = re.compile(
    r"https://api\.telegram\.org/bot[^/\s]+|sk-ant-[A-Za-z0-9_\-]+"
)


def redact_secrets(text: str) -> str:
    return _SECRET.sub("<redacted>", text)


class _RedactSecrets(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            message = str(record.msg)
        record.msg = redact_secrets(message)
        record.args = ()
        if record.exc_text:
            record.exc_text = redact_secrets(record.exc_text)
        return True


def configure_logging() -> None:
    """Keep library logs quiet, and strip tokens if one slips into a line."""
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger().addFilter(_RedactSecrets())
    for name in ("httpx", "httpcore", "telegram", "telegram.ext", "apscheduler", "anthropic"):
        logging.getLogger(name).setLevel(logging.WARNING)


def build_application(settings: Settings, db: Database, llm: LLM):
    from telegram.ext import Application, MessageHandler, filters

    coach = AndyBot(settings, db, llm)
    app = Application.builder().token(settings.telegram_token).build()

    async def on_message(update, context) -> None:
        message = update.effective_message
        user = update.effective_user
        if message is None or not message.text:
            return
        user_id = user.id if user is not None else None
        reply = coach.handle(user_id, message.text, now=message.date)
        if reply is None:
            return
        await message.reply_text(reply)

    app.add_handler(MessageHandler(filters.TEXT, on_message))
    return app


def main() -> None:
    configure_logging()
    try:
        settings = load_settings()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    db = Database(settings.database_path)
    db.initialize()
    llm = LLM(api_key=settings.anthropic_api_key, model=settings.anthropic_model)
    app = build_application(settings, db, llm)
    print("Andy is running.", flush=True)
    app.run_polling(drop_pending_updates=True, allowed_updates=["message"])


if __name__ == "__main__":
    main()
