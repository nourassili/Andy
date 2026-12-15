from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

from andy.bot import AndyBot
from andy.config import Settings
from andy.db import Database


class TemplateLLM:
    def classify(self, text: str) -> str:
        return "unclear"

    def word_left(self, *, template: str, **kwargs) -> str:
        return template


def make_bot(
    tmp_path: Path,
    llm: object | None = None,
    user_id: int = 42,
) -> tuple[AndyBot, Database]:
    settings = Settings(
        category="eating out and cafes",
        weekly_budget_cents=10000,
        timezone=ZoneInfo("America/New_York"),
        quiet_start=time(21, 0),
        quiet_end=time(9, 0),
        max_proactive_per_week=3,
        telegram_token="test-token",
        telegram_user_id=user_id,
        anthropic_api_key="",
        anthropic_model="",
        database_path=tmp_path / "andy.db",
    )
    db = Database(settings.database_path)
    db.initialize()
    return AndyBot(settings, db, llm or TemplateLLM()), db
