# Andy

Andy is a personal spending coach on Telegram. You text what you spent on eating out and cafes, and Andy replies with what is left of a $100 week. The week runs Monday through Sunday, America/New_York time.

This version is manual entry. It logs amounts you send and answers the commands below. It does not send nudges, and it does not connect to a bank.

Money is stored as integer cents. Andy replies only to the Telegram user id in `.env`.

## Set up the bot

1. In Telegram, open [@BotFather](https://t.me/BotFather).
2. Send `/newbot` and follow the prompts (name, then a username ending in `bot`).
3. BotFather replies with a token. Put it in `.env` as `TELEGRAM_BOT_TOKEN`.

Treat the token like a password. It is not written to the database or the logs.

## Find your Telegram user id

1. In Telegram, open [@userinfobot](https://t.me/userinfobot).
2. Send `/start`.
3. Copy the numeric id into `.env` as `TELEGRAM_USER_ID`.

You can also read it from your own bot, after it exists:

1. Send any message to your bot.
2. Open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser.
3. Find `"from": {"id": ...}` in the JSON. That id is `TELEGRAM_USER_ID`.

Messages from every other account are ignored.

## Run

You need Python 3.12. From this directory:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

If `python3.12` is not installed, [uv](https://docs.astral.sh/uv/) can fetch it:

```bash
uv python install 3.12
uv venv --python 3.12 .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Edit `.env`:

- `TELEGRAM_BOT_TOKEN` from BotFather
- `TELEGRAM_USER_ID` from the step above
- `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` so Andy can phrase replies

The model only writes the wording. Amounts, week boundaries, and what is left are calculated in Python. If the model is unavailable, or its reply doesn't match those numbers, Andy sends a fixed sentence instead.

```bash
python -m andy
```

Leave that process running. Andy uses long polling, so it does not need a public URL. Messages sent before the process starts are dropped; send them again after you see `Andy is running.` Stop it with Ctrl-C.

The SQLite file `andy.db` is created next to `config.toml`. Both `.env` and `andy.db` are gitignored.

Budget, timezone, quiet hours, and the weekly message cap live in `config.toml`. Quiet hours and the cap are stored for later. This version does not send scheduled messages.

## Try it

- `14 ramen`
- `coffee 6.50`
- `/left` shows spent, budget, and what is left
- `/week` lists this week's entries
- `/undo` removes the latest entry
- `/pause` turns nudges off for 7 days (none are sent in this version)
- `/delete_all`, then reply `yes`

If a message does not contain one clear amount, Andy asks. It will not guess. `about 14` and `14 or 15` are not saved.

## Text messages

The same replies can go out by text. This is a second process. The Telegram bot can keep running, and both use `andy.db`.

1. In [Twilio](https://www.twilio.com/), buy a phone number.
2. Set that number's inbound webhook to HTTP POST and your public `/sms` URL, for example `https://your-host.example/sms`.
3. Add these to `.env`:
   - `TWILIO_AUTH_TOKEN` from the Twilio console. Treat it like the bot token.
   - `ALLOWED_PHONE_NUMBER`, your cell in E.164, like `+15551234567`
   - `PUBLIC_WEBHOOK_URL`, the same URL you gave Twilio, including `https` and `/sms`

`PUBLIC_WEBHOOK_URL` has to match the webhook URL character for character. Twilio signs that exact URL. On a laptop, Twilio cannot reach `localhost`, so use a tunnel and put the tunnel URL in both places.

```bash
python -m andy.sms
```

Leave that process running. After `Andy SMS is running.`, text the Twilio number the same lines as above. Texts from every other number are ignored. The process listens on port 8080 unless `SMS_PORT` is set. Stop it with Ctrl-C.

## Put it where Twilio can reach it

The container runs that same process. `andy.db` stays on a disk at `/data`, so a restart keeps the week. The setup is for [Fly.io](https://fly.io/). Install [flyctl](https://fly.io/docs/flyctl/), sign in, and from this directory:

```bash
fly volumes create andy_data --region ewr --size 1
fly secrets set \
  TELEGRAM_BOT_TOKEN=... \
  TELEGRAM_USER_ID=... \
  TWILIO_AUTH_TOKEN=... \
  ALLOWED_PHONE_NUMBER=+15551234567 \
  PUBLIC_WEBHOOK_URL=https://andy-sms.fly.dev/sms \
  ANTHROPIC_API_KEY=... \
  ANTHROPIC_MODEL=...
fly deploy --ha=false
```

`PUBLIC_WEBHOOK_URL` is `https://`, the `app` name in `fly.toml`, and `.fly.dev/sms`. If `andy-sms` is already taken, change that name and use the new one here. Point the Twilio number's webhook at that same URL.

The process still needs `TELEGRAM_BOT_TOKEN` and `TELEGRAM_USER_ID`. The user id is whose week a text updates. The token, that id, and your phone number stay in Fly secrets.

`GET /health` answers `ok` so Fly can see the process is up. One machine stays running. The disk belongs to that machine, so leave the scale at one.

## Tests

```bash
pytest
```
