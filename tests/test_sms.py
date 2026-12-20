import io
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from andy.config import load_settings
from andy.money import week_bounds
from andy.sms import (
    SmsApp,
    compute_signature,
    sms_config_error,
    twiml,
)
from tests.helpers import make_bot

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=NY)
PROJECT = Path(__file__).resolve().parents[1]
TOKEN = "12345"
WEBHOOK = "https://example.com/sms"
PHONE = "+15551234567"
EMPTY = b'<?xml version="1.0" encoding="UTF-8"?><Response/>'


def test_twilio_published_signature():
    """Vector from Twilio's RequestValidator tests. Do not recompute the expected value."""
    params = {
        "CallSid": "CA1234567890ABCDE",
        "Caller": "+14158675309",
        "Digits": "1234",
        "From": "+14158675309",
        "To": "+18005551212",
    }
    signature = compute_signature(
        "12345",
        "https://mycompany.com/myapp.php?foo=1&bar=2",
        params,
    )
    assert signature == "RSOYDt4T1cUTdK1PDd93/VVr8B8="


def test_allowed_text_logs_and_replies(tmp_path):
    app, db = _app(tmp_path)
    status, body = _post(
        app,
        {
            "MessageSid": "SM1",
            "From": "+1 555-123-4567",
            "Body": "14 ramen",
        },
    )
    assert status == "200 OK"
    assert b"$86.00 left this week." in body
    assert b"<Message>" in body
    start, end = week_bounds(NOW, NY)
    rows = db.expenses_between(start, end)
    assert len(rows) == 1
    assert rows[0].amount_cents == 1400
    assert rows[0].note == "ramen"


def test_other_numbers_are_ignored(tmp_path):
    app, db = _app(tmp_path)
    status, body = _post(
        app,
        {
            "MessageSid": "SM2",
            "From": "+19995550000",
            "Body": "14 ramen",
        },
    )
    assert status == "200 OK"
    assert body == EMPTY
    assert db.latest_expense() is None
    assert db.get_inbound_reply("SM2") is None


def test_bad_signature_writes_nothing(tmp_path):
    app, db = _app(tmp_path)
    params = {
        "MessageSid": "SM3",
        "From": PHONE,
        "Body": "14 ramen",
    }
    status, body = _post(app, params, signature="nope")
    assert status == "403 Forbidden"
    assert body == b""
    assert db.latest_expense() is None

    status, body = _post(app, params, signature="")
    assert status == "403 Forbidden"
    assert db.latest_expense() is None


def test_replay_does_not_log_twice(tmp_path):
    app, db = _app(tmp_path)
    params = {
        "MessageSid": "SM4",
        "From": PHONE,
        "Body": "14 ramen",
    }
    first_status, first_body = _post(app, params)
    second_status, second_body = _post(app, params)
    assert first_status == "200 OK"
    assert second_status == "200 OK"
    assert first_body == second_body
    assert b"$86.00 left this week." in first_body
    start, end = week_bounds(NOW, NY)
    assert len(db.expenses_between(start, end)) == 1
    assert db.get_inbound_reply("SM4") == "$86.00 left this week."


def test_twiml_escapes_the_reply():
    assert b"a &amp; b" in twiml("a & b")
    assert twiml(None) == EMPTY
    assert twiml("") == EMPTY


def test_sms_settings_are_optional_and_stay_out_of_repr():
    empty = load_settings(
        root=PROJECT,
        environ={
            "TELEGRAM_BOT_TOKEN": "token",
            "TELEGRAM_USER_ID": "42",
            "TWILIO_AUTH_TOKEN": "",
            "ALLOWED_PHONE_NUMBER": "",
            "PUBLIC_WEBHOOK_URL": "",
        },
    )
    assert empty.twilio_auth_token == ""
    assert empty.allowed_phone_number == ""
    assert empty.public_webhook_url == ""

    loaded = load_settings(
        root=PROJECT,
        environ={
            "TELEGRAM_BOT_TOKEN": "token",
            "TELEGRAM_USER_ID": "42",
            "TWILIO_AUTH_TOKEN": "auth-secret",
            "ALLOWED_PHONE_NUMBER": "+15551234567",
            "PUBLIC_WEBHOOK_URL": "https://example.com/sms",
        },
    )
    assert loaded.twilio_auth_token == "auth-secret"
    assert loaded.allowed_phone_number == "+15551234567"
    assert loaded.public_webhook_url == "https://example.com/sms"
    assert "auth-secret" not in repr(loaded)


def test_health_writes_nothing(tmp_path):
    app, db = _app(tmp_path)
    status, body = _call(app, "GET", "/health")
    assert status == "200 OK"
    assert body == b"ok"
    assert db.latest_expense() is None

    status, body = _call(app, "POST", "/health")
    assert status == "404 Not Found"
    assert body == b""


def test_sms_process_requires_the_three_settings(tmp_path):
    bot, _db = make_bot(tmp_path)
    error = sms_config_error(bot.settings)
    assert error is not None
    assert "TWILIO_AUTH_TOKEN" in error
    assert "ALLOWED_PHONE_NUMBER" in error
    assert "PUBLIC_WEBHOOK_URL" in error

    spaced, _db = make_bot(
        tmp_path,
        twilio_auth_token=TOKEN,
        allowed_phone_number="+1 555-123-4567",
        public_webhook_url=WEBHOOK,
    )
    assert sms_config_error(spaced.settings) is None

    bad, _db = make_bot(
        tmp_path,
        twilio_auth_token=TOKEN,
        allowed_phone_number="5551234567",
        public_webhook_url=WEBHOOK,
    )
    assert sms_config_error(bad.settings) == (
        "ALLOWED_PHONE_NUMBER must be E.164, like +15551234567"
    )


def _app(tmp_path):
    bot, db = make_bot(
        tmp_path,
        twilio_auth_token=TOKEN,
        allowed_phone_number=PHONE,
        public_webhook_url=WEBHOOK,
    )
    return SmsApp(bot, clock=lambda: NOW), db


def _call(app, method, path, raw=b"", headers=None):
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": io.BytesIO(raw),
    }
    if headers:
        environ.update(headers)
    captured: dict[str, str] = {}

    def start_response(status, headers, exc_info=None):
        captured["status"] = status

    body = b"".join(app(environ, start_response))
    return captured["status"], body


def _post(app, params, signature=None):
    if signature is None:
        signature = compute_signature(TOKEN, WEBHOOK, params)
    raw = urlencode(params).encode()
    return _call(
        app,
        "POST",
        "/sms",
        raw,
        {
            "CONTENT_TYPE": "application/x-www-form-urlencoded",
            "HTTP_X_TWILIO_SIGNATURE": signature,
        },
    )
