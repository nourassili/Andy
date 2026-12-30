"""Load config.toml and environment secrets."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Mapping
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    category: str
    weekly_budget_cents: int
    timezone: ZoneInfo
    quiet_start: time
    quiet_end: time
    max_proactive_per_week: int
    telegram_token: str
    telegram_user_id: int
    anthropic_api_key: str
    anthropic_model: str
    database_path: Path
    twilio_auth_token: str = ""
    allowed_phone_number: str = ""
    public_webhook_url: str = ""

    def __repr__(self) -> str:
        return (
            f"Settings(category={self.category!r}, "
            f"weekly_budget_cents={self.weekly_budget_cents}, "
            f"timezone={self.timezone.key!r}, "
            f"telegram_user_id={self.telegram_user_id})"
        )


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def load_environment(
    root: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Read .env with process overrides, independent of bot credentials."""
    project = project_root() if root is None else root
    merged = _load_dotenv(project / ".env")
    merged.update(os.environ if environ is None else environ)
    return merged


@dataclass(frozen=True, repr=False)
class PlaidSettings:
    client_id: str
    secret: str
    encryption_key: str


def load_plaid_settings(*, production: bool = False) -> PlaidSettings:
    env = load_environment()
    expected = "production" if production else "sandbox"
    if env.get("PLAID_ENV", "sandbox").strip().lower() != expected:
        raise ValueError(f"This command requires PLAID_ENV={expected}")
    if production:
        secret = _required(env, "PLAID_PRODUCTION_SECRET")
    else:
        # Existing Sandbox installations used PLAID_SECRET.
        secret = env.get("PLAID_SANDBOX_SECRET", "").strip() or env.get("PLAID_SECRET", "").strip()
        if not secret:
            raise ValueError("Set PLAID_SANDBOX_SECRET in .env")
    return PlaidSettings(
        client_id=_required(env, "PLAID_CLIENT_ID"),
        secret=secret,
        encryption_key=_required(env, "TOKEN_ENCRYPTION_KEY"),
    )


def load_settings(
    root: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    project = project_root() if root is None else root
    merged = load_environment(project, environ)

    config_path = project / "config.toml"
    if not config_path.is_file():
        raise ValueError("Missing config.toml")
    with config_path.open("rb") as handle:
        data = tomllib.load(handle)

    category = str(data["category"]).strip()
    if not category:
        raise ValueError("category must not be empty")
    budget = int(data["weekly_budget_cents"])
    if budget <= 0:
        raise ValueError("weekly_budget_cents must be positive")
    cap = int(data["max_proactive_per_week"])
    if cap < 0:
        raise ValueError("max_proactive_per_week must be zero or more")

    token = _required(merged, "TELEGRAM_BOT_TOKEN")
    user_raw = _required(merged, "TELEGRAM_USER_ID")
    try:
        user_id = int(user_raw)
    except ValueError as exc:
        raise ValueError("TELEGRAM_USER_ID must be a number") from exc

    db_raw = merged.get("DATABASE_PATH", "").strip()
    if db_raw:
        database_path = Path(db_raw)
        if not database_path.is_absolute():
            database_path = project / database_path
    else:
        database_path = project / "andy.db"

    return Settings(
        category=category,
        weekly_budget_cents=budget,
        timezone=ZoneInfo(str(data["timezone"])),
        quiet_start=_parse_time(str(data["quiet_start"])),
        quiet_end=_parse_time(str(data["quiet_end"])),
        max_proactive_per_week=cap,
        telegram_token=token,
        telegram_user_id=user_id,
        anthropic_api_key=merged.get("ANTHROPIC_API_KEY", "").strip(),
        anthropic_model=merged.get("ANTHROPIC_MODEL", "").strip(),
        database_path=database_path,
        twilio_auth_token=merged.get("TWILIO_AUTH_TOKEN", "").strip(),
        allowed_phone_number=merged.get("ALLOWED_PHONE_NUMBER", "").strip(),
        public_webhook_url=merged.get("PUBLIC_WEBHOOK_URL", "").strip(),
    )


def _required(env: Mapping[str, str], key: str) -> str:
    value = env.get(key, "").strip()
    if not value:
        raise ValueError(f"Set {key} in .env")
    return value


def _parse_time(value: str) -> time:
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError as exc:
        raise ValueError(f"Expected HH:MM, got {value!r}") from exc


def _load_dotenv(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values
