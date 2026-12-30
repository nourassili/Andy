# Andy

Andy is a personal spending coach on Telegram. You text what you spent on eating out and cafes, and Andy replies with what is left of a $100 week. The week runs Monday through Sunday, America/New_York time.

The messaging bot uses manual entry. Separate Plaid commands import [simulated transactions](#plaid-sandbox-cli) or [real bank data](#plaid-production-cli) into PostgreSQL.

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
uv venv --python 3.12 --seed .venv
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

`PUBLIC_WEBHOOK_URL` has to match the webhook URL character for character. Twilio signs that exact URL. On a laptop, Twilio cannot reach `localhost`, so use a tunnel and put the tunnel URL in both places. Buying the number and hosting the process sit outside this repo.

```bash
python -m andy.sms
```

Leave that process running. After `Andy SMS is running.`, text the Twilio number the same lines as above. Texts from every other number are ignored. The process listens on port 8080 unless `SMS_PORT` is set. Stop it with Ctrl-C.

## Plaid Sandbox CLI

Run from the project root with Python 3.12+ and the virtual environment activated. This command works independently of the messaging bot, website and webhook server.

Install the dependencies and generate a Fernet key **once** if you don't have one yet.

```bash
python -m pip install -e .
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Set these values in your local `.env` without overwriting any existing settings.

- `DATABASE_URL` — pooled connection string for a Neon branch with the nine tables below. The CLI writes to this database and runs no migrations.
- `PLAID_ENV=sandbox`
- `PLAID_CLIENT_ID` and `PLAID_SANDBOX_SECRET` — use your [Plaid Sandbox credentials](https://dashboard.plaid.com/developers/keys). Existing Sandbox setups can keep using `PLAID_SECRET`.
- `TOKEN_ENCRYPTION_KEY` — the generated key. Keep it private and reuse it on later runs to decrypt the stored access token.

**Use an existing [Sandbox Studio](https://plaid.com/docs/sandbox/studio/) Item** such as College Student at Tartan Bank.

```bash
python -m andy.plaid.sandbox --studio
```

In Studio, select the Item in the API explorer. If necessary, launch Link from the profile with Transactions enabled and select the saved bank first. Copy the Item's `access-sandbox-…` token into the hidden terminal prompt. The Item ID and profile phone number cannot authorize API calls. Use the same Plaid team for the token and API keys.

The CLI verifies the token with Plaid, then saves it encrypted for `plaid-studio@andy.invalid`. This mode supports one Studio Item per database. Keep using `--studio` on later runs to reuse it without another prompt.

**Create a separate simulated connection** with `python -m andy.plaid.sandbox` (no flag). This uses `plaid-sandbox@andy.invalid` and [Plaid's dynamic transaction account](https://plaid.com/docs/sandbox/test-credentials/) at First Platypus Bank.

Both modes fetch changes from their own saved cursors. If Plaid is still preparing data after the initial retries, run the same command again shortly.

Inspect `accounts` and `transactions` in Neon. Each run records its status in `plaid_sync_runs` and saves its cursor in `plaid_sync_state` alongside the committed changes. Amounts use integer cents with Plaid's sign convention. Positive amounts represent outflows. The importer preserves Plaid categories and leaves Andy's `transaction_type` as `unknown` until classification is implemented.

## Plaid Production CLI

This single-user command saves real bank data to the same `DATABASE_URL`. It uses the reserved user `plaid-production@andy.invalid` and supports one bank connection. Anyone with read access to the tables can see the transaction details. The access token is encrypted separately.

With the Python environment above active, set `PLAID_PRODUCTION_SECRET` in your local `.env`. Use the matching `PLAID_CLIENT_ID`, keep your existing `TOKEN_ENCRYPTION_KEY`, and leave `PLAID_ENV=sandbox` as the default. Your Plaid account needs Production access for Transactions.

```bash
PLAID_ENV=production python -m andy.plaid.connect
```

On the first run, select your bank in [Plaid Hosted Link](https://plaid.com/docs/link/hosted-link/) and authorize only the accounts you want to import. Sign in through the browser, keeping the terminal open. The command waits up to 15 minutes. It requests 30 days of history by default. To request more, append e.g. `--days 90` **on the first run**. [Plaid fixes this window when you link](https://plaid.com/docs/transactions/).

Rerun the same command to fetch changes or pick up history that was still processing. The command reuses the saved Item. No Twilio, web server, webhook or migration is required.

**Before deleting local data**, revoke the bank connection while the encrypted token and its key are still available.

```bash
PLAID_ENV=production python -m andy.plaid.connect --disconnect
```

This calls [Plaid's Item removal endpoint](https://plaid.com/docs/api/items/#itemremove) and marks the Item disconnected. It leaves the imported rows in Neon. Deleting local records alone does not revoke Plaid access. When cleaning up, scope the rows to the Production user's UUID and its Item ID, including the sync history. Remove the reserved user last if you want to start over.

## Neon and Alembic

The nine PostgreSQL models live in `andy/postgres/models.py`. Set `DATABASE_URL` to the pooled Neon URL and `DATABASE_DIRECT_URL` to the direct URL for the same branch and database in your local `.env`. Keep the TLS options from Neon. The PostgreSQL code reads these settings independently of Telegram credentials.

**Existing Neon database** — If the nine tables and triggers already match `migrations/versions/0001_neon.py` and Alembic hasn't been initialized, register the baseline once from the repository root.

```bash
alembic stamp 0001_neon
```

Stamping writes the revision to `public.alembic_version`, creating that tracking table if necessary. It skips the baseline DDL and does not verify the schema. Running the initial upgrade on an existing, unstamped database will attempt to create objects that already exist.

**Empty development database** — Run `alembic upgrade head` to create the schema, including the update triggers. The baseline blocks downgrades that would drop the original tables.

For application code, call `create_session_factory()` from `andy.postgres.session` once per process. Use `with factory.begin() as session:` for each transaction. The context manager commits on success, rolls back on error, and closes the session. Set the authenticated user's `user_id` explicitly when creating accounts and transactions.

## Tests

```bash
pytest
```
