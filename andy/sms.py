"""Twilio webhook. Same coach as Telegram, for one allowed phone number."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from urllib.parse import parse_qsl
from xml.sax.saxutils import escape

from andy.bot import AndyBot
from andy.config import Settings, load_settings
from andy.db import Database
from andy.llm import LLM
from andy.main import configure_logging

_E164 = re.compile(r"^\+[1-9]\d{1,14}$")
_EMPTY_TWIML = b'<?xml version="1.0" encoding="UTF-8"?><Response/>'


def normalize_phone(value: str) -> str:
    """Drop spaces and dashes so +1 555-123-4567 matches +15551234567."""
    return re.sub(r"[\s-]", "", value.strip())


def compute_signature(auth_token: str, url: str, params: Mapping[str, str]) -> str:
    """HMAC-SHA1 of the exact webhook URL plus POST fields in sorted order.

    This is Twilio's rule. The URL is the configured public URL, not the
    Host header of the incoming request.
    """
    payload = url
    for key in sorted(params):
        payload += key + params[key]
    digest = hmac.new(
        auth_token.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def signature_valid(
    auth_token: str,
    url: str,
    params: Mapping[str, str],
    signature: str,
) -> bool:
    if not signature:
        return False
    expected = compute_signature(auth_token, url, params)
    return hmac.compare_digest(expected, signature)


def twiml(reply: str | None) -> bytes:
    if not reply:
        return _EMPTY_TWIML
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Message>{escape(reply)}</Message></Response>"
    )
    return xml.encode("utf-8")


def sms_config_error(settings: Settings) -> str | None:
    """Why the SMS process should stop, or None when it can listen."""
    missing = [
        name
        for name, value in (
            ("TWILIO_AUTH_TOKEN", settings.twilio_auth_token),
            ("ALLOWED_PHONE_NUMBER", settings.allowed_phone_number),
            ("PUBLIC_WEBHOOK_URL", settings.public_webhook_url),
        )
        if not value
    ]
    if missing:
        return f"Set {', '.join(missing)} in .env"
    if _E164.fullmatch(normalize_phone(settings.allowed_phone_number)) is None:
        return "ALLOWED_PHONE_NUMBER must be E.164, like +15551234567"
    return None


class SmsApp:
    """POST /sms. One request at a time is enough for a single phone."""

    def __init__(
        self,
        coach: AndyBot,
        clock: Callable[[], datetime] | None = None,
    ):
        self.coach = coach
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def __call__(self, environ, start_response):
        method = environ.get("REQUEST_METHOD", "")
        path = environ.get("PATH_INFO", "")
        if path == "/health" and method == "GET":
            return _respond(start_response, "200 OK", b"ok")
        if path != "/sms" or method != "POST":
            return _respond(start_response, "404 Not Found", b"")

        params = _form_params(environ)
        settings = self.coach.settings
        signature = environ.get("HTTP_X_TWILIO_SIGNATURE", "")
        if not signature_valid(
            settings.twilio_auth_token,
            settings.public_webhook_url,
            params,
            signature,
        ):
            return _respond(start_response, "403 Forbidden", b"")

        sid = params.get("MessageSid", "").strip()
        if sid:
            stored = self.coach.db.get_inbound_reply(sid)
            if stored is not None:
                return _respond(start_response, "200 OK", twiml(stored), xml=True)

        sender = normalize_phone(params.get("From", ""))
        allowed = normalize_phone(settings.allowed_phone_number)
        if sender != allowed or _E164.fullmatch(sender) is None:
            return _respond(start_response, "200 OK", _EMPTY_TWIML, xml=True)

        reply = self.coach.handle(
            settings.telegram_user_id,
            params.get("Body", ""),
            now=self.clock(),
        )
        text = reply or ""
        if sid:
            self.coach.db.save_inbound_reply(sid, text)
        return _respond(start_response, "200 OK", twiml(reply), xml=True)


def listen_port(environ: Mapping[str, str] | None = None) -> int:
    source = os.environ if environ is None else environ
    raw = source.get("SMS_PORT", "").strip() or "8080"
    try:
        port = int(raw)
    except ValueError as exc:
        raise SystemExit("SMS_PORT must be a number") from exc
    if not 1 <= port <= 65535:
        raise SystemExit("SMS_PORT must be a number")
    return port


def main() -> None:
    configure_logging()
    try:
        settings = load_settings()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    error = sms_config_error(settings)
    if error:
        raise SystemExit(error)
    db = Database(settings.database_path)
    db.initialize()
    llm = LLM(api_key=settings.anthropic_api_key, model=settings.anthropic_model)
    app = SmsApp(AndyBot(settings, db, llm))
    from wsgiref.simple_server import make_server

    print("Andy SMS is running.", flush=True)
    make_server("", listen_port(), app).serve_forever()


def _form_params(environ) -> dict[str, str]:
    try:
        length = int(environ.get("CONTENT_LENGTH") or "0")
    except ValueError:
        length = 0
    if length < 0:
        length = 0
    raw = environ["wsgi.input"].read(length) if length else b""
    pairs = parse_qsl(raw.decode("utf-8"), keep_blank_values=True)
    return dict(pairs)


def _respond(start_response, status: str, body: bytes, xml: bool = False):
    headers = [("Content-Length", str(len(body)))]
    if xml:
        headers.insert(0, ("Content-Type", "text/xml; charset=utf-8"))
    start_response(status, headers)
    return [body]


if __name__ == "__main__":
    main()
